#!/usr/bin/env python3
"""Servidor MCP (stdio) da API Sympla Produtor, somente leitura. Só biblioteca padrão do Python.

Chaves, por variável de ambiente ou arquivo .env (o ambiente prevalece):
  SYMPLA_TOKEN=...            conta principal ("principal")
  SYMPLA_TOKEN_<NOME>=...     outras contas (ex.: SYMPLA_TOKEN_PRODUTORA)
  SYMPLA_ENV_FILE=...         caminho do .env (padrão: ~/.config/sympla-mcp/.env)

Projeto independente, sem vínculo com a Sympla. Check-in e qualquer escrita ficam de fora de propósito.
"""
import json, os, ssl, sys, threading, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
from pathlib import Path

__version__ = "0.1.0"
BASE = "https://api.sympla.com.br/public/v1.6.0"
ENV = Path(os.environ.get("SYMPLA_ENV_FILE") or "~/.config/sympla-mcp/.env").expanduser()
SSL = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if Path("/etc/ssl/cert.pem").exists() else None)
TTL = 5 * 60
LIMITE_TEXTO = 60_000
trava = threading.Lock()
cache = {}


# ---------------- API Sympla ----------------
def contas():
    pares = []
    if ENV.exists():
        for linha in ENV.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if "=" in linha and not linha.startswith("#"):
                pares.append(linha.split("=", 1))
    pares += os.environ.items()
    c = {}
    for k, v in pares:
        k, v = k.strip(), v.strip().strip("'\"")
        if v and (k == "SYMPLA_TOKEN" or k.startswith("SYMPLA_TOKEN_")):
            c[k[len("SYMPLA_TOKEN"):].lstrip("_").lower() or "principal"] = v
    return c


def token(conta):
    c = contas()
    if not c:
        raise RuntimeError(f"Nenhuma chave: defina SYMPLA_TOKEN no ambiente ou em {ENV}")
    conta = (conta or "principal").lower()
    if conta not in c:
        raise RuntimeError(f"Conta '{conta}' não configurada. Contas: {', '.join(c)}")
    return c[conta]


def get(conta, caminho, params=None):
    url = BASE + "/" + caminho.lstrip("/")
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"s_token": token(conta), "Accept": "application/json",
                                               "User-Agent": f"sympla-mcp/{__version__}"})  # UA padrão leva 1010
    with trava:
        for tentativa in range(3):
            try:
                with urllib.request.urlopen(req, timeout=30, context=SSL) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                corpo = e.read().decode(errors="replace")[:300]
                if e.code == 429 and tentativa < 2:
                    time.sleep(5 * (tentativa + 1)); continue
                raise RuntimeError(f"Sympla respondeu {e.code} em {caminho}: {corpo}")
            except urllib.error.URLError as e:
                raise RuntimeError(f"Sem conexão com a Sympla: {e.reason}")


def todos(conta, caminho, params=None, forcar=False):
    chave = (conta, caminho, json.dumps(params or {}, sort_keys=True))
    if not forcar and chave in cache and time.time() - cache[chave][0] < TTL:
        return cache[chave][1]
    params = dict(params or {}); params.setdefault("page_size", 200)
    itens = []
    while True:
        r = get(conta, caminho, params)
        itens += r.get("data", [])
        prox = (r.get("pagination") or {}).get("next_cursor")
        if not prox or len(itens) > 20000:
            break
        params["cursor"] = prox
    cache[chave] = (time.time(), itens)
    return itens


# ---------------- ajudantes ----------------
def dt(v):
    return (v or "")[:16].replace("T", " ")


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def checkin_ok(p):
    c = p.get("checkin") if "checkin" in p else p.get("check_in")
    if isinstance(c, list):
        return any(x.get("check_in") for x in c if isinstance(x, dict))
    if isinstance(c, dict):
        return bool(c.get("check_in"))
    return bool(c)


def evento(conta, eid):
    e = get(conta, f"events/{urllib.parse.quote(str(eid), safe='')}")
    return e.get("data", e)


def resumo_evento(e):
    st = "cancelado" if e.get("cancelled") else ("publicado" if e.get("published") else "não publicado")
    return {"id": e.get("id"), "nome": e.get("name"), "inicio": dt(e.get("start_date")),
            "fim": dt(e.get("end_date")), "status": st, "local": (e.get("address") or {}).get("name"),
            "url": e.get("url")}


# ---------------- ferramentas ----------------
def t_status(a):
    saida = {"arquivo_chaves": str(ENV), "contas": {}}
    for nome in contas():
        try:
            evs = todos(nome, "events", {"published": "all"}, forcar=True)
            saida["contas"][nome] = {"ok": True, "eventos_visiveis": len(evs)}
        except Exception as e:
            saida["contas"][nome] = {"ok": False, "erro": str(e)}
    if not saida["contas"]:
        saida["aviso"] = "Nenhuma chave configurada (SYMPLA_TOKEN)"
    elif all(v.get("eventos_visiveis") == 0 for v in saida["contas"].values()):
        saida["aviso"] = ("Chave válida, mas 0 eventos: a API só mostra eventos da conta DONA da chave. "
                          "Eventos compartilhados (acesso Gerente) não aparecem; é preciso a chave da conta dona "
                          "(Minha conta → Integrações → Chave de acesso), configurada como SYMPLA_TOKEN_<NOME>.")
    return saida


def t_eventos(a):
    params = {"published": "all" if a.get("todos") else "published", "timezone": "America/Sao_Paulo",
              "sort": "desc", "field_sort": "start_date"}
    if a.get("desde"):
        params["from"] = a["desde"] + "T00:00:00"
    evs = todos(a.get("conta"), "events", params, a.get("atualizar"))
    busca = (a.get("busca") or "").lower()
    evs = [resumo_evento(e) for e in evs if busca in (e.get("name") or "").lower()]
    return {"total": len(evs), "eventos": evs[: a.get("limite", 50)]}


def t_evento(a):
    return evento(a.get("conta"), a["id"])


def t_resumo(a):
    conta, eid, f = a.get("conta"), a["id"], a.get("atualizar")
    e = evento(conta, eid)
    peds = todos(conta, f"events/{eid}/orders", {"cancelled_filter": "none"}, f)
    ps = todos(conta, f"events/{eid}/participants", {"cancelled_filter": "none"}, f)
    por_dia = Counter((o.get("order_date") or "")[:10] for o in peds)
    return {"evento": resumo_evento(e), "pedidos": len(peds), "ingressos": len(ps),
            "check_ins": sum(checkin_ok(p) for p in ps),
            "valor_bruto": round(sum(num(o.get("order_total_sale_price")) for o in peds), 2),
            "valor_liquido": round(sum(num(o.get("order_total_net_value")) for o in peds), 2),
            "por_tipo_ingresso": dict(Counter(p.get("ticket_name") or "?" for p in ps).most_common()),
            "pedidos_ultimos_dias": dict(sorted(por_dia.items())[-7:]),
            "obs": "Cancelados fora. Valores em R$."}


def t_pedidos(a):
    conta, eid = a.get("conta"), a["id"]
    peds = todos(conta, f"events/{eid}/orders",
                 {"cancelled_filter": "include" if a.get("cancelados") else "none"}, a.get("atualizar"))
    peds = sorted(peds, key=lambda o: o.get("order_date") or "", reverse=True)
    lista = [{"id": o.get("id"), "data": dt(o.get("order_date")), "status": o.get("order_status"),
              "total": num(o.get("order_total_sale_price")), "cupom": o.get("discount_code") or None,
              "comprador": f"{o.get('buyer_first_name', '')} {o.get('buyer_last_name', '')}".strip()}
             for o in peds]
    return {"total": len(lista), "pedidos": lista[: a.get("limite", 50)]}


def t_participantes(a):
    conta, eid = a.get("conta"), a["id"]
    ps = todos(conta, f"events/{eid}/participants",
               {"cancelled_filter": "include" if a.get("cancelados") else "none"}, a.get("atualizar"))
    busca = (a.get("busca") or "").lower()
    lista = []
    for p in ps:
        nome = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        if busca and busca not in nome.lower() and busca not in str(p.get("ticket_number", "")).lower():
            continue
        item = {"ingresso": p.get("ticket_number"), "tipo": p.get("ticket_name"), "nome": nome,
                "pedido": p.get("order_id"), "check_in": checkin_ok(p)}
        if a.get("com_email"):
            item["email"] = p.get("email")
        lista.append(item)
    return {"total": len(lista), "participantes": lista[: a.get("limite", 50)]}


def t_cupons(a):
    conta, eid, f = a.get("conta"), a["id"], a.get("atualizar")
    peds = todos(conta, f"events/{eid}/orders", {"cancelled_filter": "none"}, f)
    ps = todos(conta, f"events/{eid}/participants", {"cancelled_filter": "none"}, f)
    cup = {o.get("id"): (o.get("discount_code") or "").strip() or "(sem cupom)" for o in peds}
    agg = {}
    novo = lambda: {"pedidos": 0, "ingressos": 0, "check_ins": 0, "bruto": 0.0, "liquido": 0.0, "tipos": Counter()}
    for o in peds:
        g = agg.setdefault(cup[o.get("id")], novo())
        g["pedidos"] += 1; g["bruto"] += num(o.get("order_total_sale_price")); g["liquido"] += num(o.get("order_total_net_value"))
    for p in ps:
        g = agg.setdefault(cup.get(p.get("order_id"), "(sem cupom)"), novo())
        g["ingressos"] += 1; g["check_ins"] += checkin_ok(p); g["tipos"][p.get("ticket_name") or "?"] += 1
    ordem = sorted(agg.items(), key=lambda kv: (kv[0] == "(sem cupom)", -kv[1]["ingressos"]))
    return {"evento": eid, "cupons": [{"cupom": c, **{k: (round(v, 2) if isinstance(v, float) else
                                                         dict(v) if isinstance(v, Counter) else v)
                                                      for k, v in g.items()}} for c, g in ordem]}


def t_get(a):
    cam = a["caminho"].lstrip("/")
    if cam.startswith("http"):
        raise RuntimeError("Passe só o caminho, ex.: 'events?published=all'")
    txt = json.dumps(get(a.get("conta"), cam), ensure_ascii=False)
    return txt if len(txt) <= LIMITE_TEXTO else txt[:LIMITE_TEXTO] + "\n…(cortado)"


CONTA = {"type": "string", "description": "Conta configurada (padrão 'principal' = SYMPLA_TOKEN)"}
ID = {"type": "string", "description": "id do evento (número da URL do Sympla)"}
ATUALIZAR = {"type": "boolean", "description": "Ignora o cache de 5 min"}
LIMITE = {"type": "integer", "default": 50}
FERRAMENTAS = [
    ("sympla_status", t_status, "Mostra as contas (chaves) configuradas e quantos eventos cada uma enxerga. "
     "Use primeiro: 0 eventos = chave não é da conta dona dos eventos.", {}, []),
    ("sympla_eventos", t_eventos, "Lista eventos (id, nome, data, status, local). Padrão: só publicados, mais recentes primeiro.",
     {"conta": CONTA, "todos": {"type": "boolean", "description": "Inclui não publicados/cancelados"},
      "desde": {"type": "string", "description": "AAAA-MM-DD"}, "busca": {"type": "string"},
      "limite": LIMITE, "atualizar": ATUALIZAR}, []),
    ("sympla_evento", t_evento, "Dados completos de um evento pelo id.", {"conta": CONTA, "id": ID}, ["id"]),
    ("sympla_resumo", t_resumo, "Resumo de vendas do evento: pedidos, ingressos, check-ins, valor bruto e líquido, "
     "por tipo de ingresso e pedidos dos últimos 7 dias com venda.", {"conta": CONTA, "id": ID, "atualizar": ATUALIZAR}, ["id"]),
    ("sympla_pedidos", t_pedidos, "Pedidos do evento (data, status, total, cupom, comprador), mais recentes primeiro.",
     {"conta": CONTA, "id": ID, "cancelados": {"type": "boolean"}, "limite": LIMITE, "atualizar": ATUALIZAR}, ["id"]),
    ("sympla_participantes", t_participantes, "Participantes do evento (nº do ingresso, tipo, nome, check-in). "
     "E-mail só com com_email=true. Busca por nome ou nº do ingresso.",
     {"conta": CONTA, "id": ID, "busca": {"type": "string"}, "cancelados": {"type": "boolean"},
      "com_email": {"type": "boolean"}, "limite": LIMITE, "atualizar": ATUALIZAR}, ["id"]),
    ("sympla_cupons", t_cupons, "Desempenho por cupom de desconto: pedidos, ingressos, check-ins, valores e tipos de ingresso.",
     {"conta": CONTA, "id": ID, "atualizar": ATUALIZAR}, ["id"]),
    ("sympla_get", t_get, "GET somente leitura em qualquer caminho da API v1.6.0 "
     "(ex.: 'events/123/orders/ABC', 'events/123/participants/ticketNumber/XYZ').",
     {"conta": CONTA, "caminho": {"type": "string"}}, ["caminho"]),
]
POR_NOME = {f[0]: f for f in FERRAMENTAS}


# ---------------- protocolo MCP (JSON-RPC por stdio) ----------------
def responder(id_, resultado=None, erro=None):
    msg = {"jsonrpc": "2.0", "id": id_}
    msg["error" if erro else "result"] = erro or resultado
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n"); sys.stdout.flush()


def tratar(m):
    metodo, id_, p = m.get("method"), m.get("id"), m.get("params") or {}
    if id_ is None:
        return
    if metodo == "initialize":
        return responder(id_, {"protocolVersion": p.get("protocolVersion", "2025-06-18"),
                               "capabilities": {"tools": {}},
                               "serverInfo": {"name": "sympla", "version": __version__},
                               "instructions": "API Sympla Produtor, só leitura. Rode sympla_status primeiro: a API só "
                                               "enxerga eventos da conta dona da chave."})
    if metodo == "ping":
        return responder(id_, {})
    if metodo == "tools/list":
        return responder(id_, {"tools": [{"name": n, "description": d,
                                          "inputSchema": {"type": "object", "properties": props, "required": req},
                                          "annotations": {"readOnlyHint": True, "openWorldHint": True}}
                                         for n, _, d, props, req in FERRAMENTAS]})
    if metodo == "tools/call":
        f = POR_NOME.get(p.get("name"))
        if not f:
            return responder(id_, erro={"code": -32602, "message": f"Ferramenta desconhecida: {p.get('name')}"})
        try:
            r = f[1](p.get("arguments") or {})
            txt = r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
            return responder(id_, {"content": [{"type": "text", "text": txt}]})
        except Exception as e:
            return responder(id_, {"content": [{"type": "text", "text": f"Erro: {e}"}], "isError": True})
    responder(id_, erro={"code": -32601, "message": f"Método não suportado: {metodo}"})


def main():
    for fluxo in (sys.stdin, sys.stdout):
        fluxo.reconfigure(encoding="utf-8")
    for linha in sys.stdin:
        linha = linha.strip()
        if not linha:
            continue
        try:
            m = json.loads(linha)
        except ValueError:
            responder(None, erro={"code": -32700, "message": "JSON inválido"}); continue
        for item in (m if isinstance(m, list) else [m]):
            tratar(item)


if __name__ == "__main__":
    main()
