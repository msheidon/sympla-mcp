import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import sympla_mcp as s

PEDIDOS = [
    {"id": "P1", "order_date": "2026-01-02 10:00:00", "order_total_sale_price": 100, "order_total_net_value": 90,
     "discount_code": "AMIGO", "buyer_first_name": "Ana", "buyer_last_name": "Teste"},
    {"id": "P2", "order_date": "2026-01-03 10:00:00", "order_total_sale_price": "50.5", "order_total_net_value": None},
]
PARTICIPANTES = [
    {"order_id": "P1", "ticket_name": "Pista", "ticket_number": "T1", "first_name": "Ana", "email": "ana@example.com",
     "checkin": [{"check_in": True}]},
    {"order_id": "P1", "ticket_name": "Pista", "ticket_number": "T2", "first_name": "Bia", "checkin": []},
    {"order_id": "P2", "ticket_name": "VIP", "ticket_number": "T3", "first_name": "Caio", "check_in": {"check_in": False}},
]


def api_falsa(req, **_):
    url = req.full_url
    if "/orders" in url:
        # duas páginas, para exercitar o cursor
        corpo = ({"data": PEDIDOS[1:], "pagination": {}} if "cursor=pag2" in url
                 else {"data": PEDIDOS[:1], "pagination": {"next_cursor": "pag2"}})
    elif "/participants" in url:
        corpo = {"data": PARTICIPANTES}
    elif "/events/1" in url:
        corpo = {"data": {"id": 1, "name": "Festa", "published": 1}}
    else:
        corpo = {"data": [{"id": 1, "name": "Festa"}, {"id": 2, "name": "Show"}]}
    return io.BytesIO(json.dumps(corpo).encode())


class Base(unittest.TestCase):
    def setUp(self):
        s.cache.clear()
        for p in (mock.patch.dict(os.environ, {"SYMPLA_TOKEN": "falsa"}, clear=True),
                  mock.patch.object(s, "ENV", Path("/nao/existe/.env"))):
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("urllib.request.urlopen", side_effect=api_falsa)
        self.urlopen = p.start()
        self.addCleanup(p.stop)


class Ferramentas(Base):
    def test_resumo_soma_todas_as_paginas(self):
        r = s.t_resumo({"id": "1"})
        self.assertEqual((r["pedidos"], r["ingressos"], r["check_ins"]), (2, 3, 1))
        self.assertEqual((r["valor_bruto"], r["valor_liquido"]), (150.5, 90.0))
        self.assertEqual(r["por_tipo_ingresso"], {"Pista": 2, "VIP": 1})

    def test_cupons(self):
        amigo, sem = s.t_cupons({"id": "1"})["cupons"]
        self.assertEqual((amigo["cupom"], amigo["ingressos"], amigo["check_ins"]), ("AMIGO", 2, 1))
        self.assertEqual((sem["cupom"], sem["pedidos"]), ("(sem cupom)", 1))

    def test_email_so_quando_pedido(self):
        self.assertNotIn("email", s.t_participantes({"id": "1"})["participantes"][0])
        self.assertIn("email", s.t_participantes({"id": "1", "com_email": True})["participantes"][0])

    def test_busca_e_cache(self):
        self.assertEqual(s.t_eventos({"busca": "show"})["total"], 1)
        self.assertEqual(s.t_eventos({})["total"], 2)
        self.assertEqual(self.urlopen.call_count, 1)

    def test_so_get_e_so_no_host_da_sympla(self):
        for caminho in ("events", "//example.com/x", "@example.com/x"):
            s.t_get({"caminho": caminho})
            req = self.urlopen.call_args[0][0]
            self.assertEqual((req.get_method(), req.host), ("GET", "api.sympla.com.br"))
        with self.assertRaises(RuntimeError):
            s.t_get({"caminho": "https://example.com"})

    def test_tenta_de_novo_no_429(self):
        erro = urllib.error.HTTPError("u", 429, "", {}, io.BytesIO(b""))
        self.urlopen.side_effect = [erro, io.BytesIO(b'{"data": []}')]
        with mock.patch("time.sleep") as espera:
            self.assertEqual(s.get(None, "events"), {"data": []})
        espera.assert_called_once()


class Chaves(Base):
    def test_ambiente_prevalece_sobre_arquivo(self):
        with tempfile.TemporaryDirectory() as d:
            env = Path(d) / ".env"
            env.write_text("# nota\nSYMPLA_TOKEN=arquivo\nSYMPLA_TOKEN_LOJA='b'\nSYMPLA_TOKENX=c\n", encoding="utf-8")
            with mock.patch.object(s, "ENV", env):
                self.assertEqual(s.contas(), {"principal": "falsa", "loja": "b"})

    def test_sem_chave_e_conta_errada(self):
        with self.assertRaisesRegex(RuntimeError, "não configurada"):
            s.token("outra")
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(RuntimeError, "Nenhuma chave"):
            s.token(None)


class Protocolo(unittest.TestCase):
    def test_conversa_por_stdio(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "sympla_eventos"}},
                {"jsonrpc": "2.0", "id": 4, "method": "nada"}]
        env = {k: v for k, v in os.environ.items() if not k.startswith("SYMPLA_")}
        env["SYMPLA_ENV_FILE"] = "/nao/existe/.env"
        r = subprocess.run([sys.executable, str(RAIZ / "sympla_mcp.py")], env=env, encoding="utf-8",
                           input="\n".join(map(json.dumps, msgs)) + "\nlixo\n", capture_output=True, timeout=20)
        saida = [json.loads(x) for x in r.stdout.splitlines()]
        self.assertEqual([m["id"] for m in saida], [1, 2, 3, 4, None])
        self.assertEqual(saida[0]["result"]["serverInfo"]["version"], s.__version__)
        ferramentas = saida[1]["result"]["tools"]
        self.assertEqual(len(ferramentas), 8)
        self.assertTrue(all(f["annotations"]["readOnlyHint"] for f in ferramentas))
        self.assertTrue(saida[2]["result"]["isError"])
        self.assertEqual(saida[3]["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
