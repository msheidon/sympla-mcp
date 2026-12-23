# sympla-mcp

Servidor [MCP](https://modelcontextprotocol.io) **somente leitura** para a API Sympla Produtor. Pergunte ao Claude (ou a outro cliente MCP) como estão as vendas, os check-ins e os cupons dos seus eventos.

- Um arquivo Python, sem dependências (Python 3.9+)
- Várias contas Sympla ao mesmo tempo
- Não faz check-in nem altera nada

> Projeto independente, sem vínculo com a Sympla.

## Instalação

1. No Sympla, copie a chave em **Minha conta → Integrações → Chave de acesso**. Use a conta **dona** dos eventos: a API não mostra eventos apenas compartilhados com você.
2. Crie `~/.config/sympla-mcp/.env` a partir do `.env.example`:

   ```
   SYMPLA_TOKEN=sua_chave
   ```

3. Baixe este repositório e registre o servidor. No Claude Code:

   ```bash
   claude mcp add sympla -- python3 /caminho/para/sympla_mcp.py
   ```

   Em clientes que usam arquivo JSON:

   ```json
   {
     "mcpServers": {
       "sympla": { "command": "python3", "args": ["/caminho/para/sympla_mcp.py"] }
     }
   }
   ```

4. Peça: "rode sympla_status".

Para outra conta, acrescente `SYMPLA_TOKEN_PRODUTORA=...` e use `conta: "produtora"`. As chaves também podem vir de variáveis de ambiente. `SYMPLA_ENV_FILE` muda o caminho do `.env`.

## Ferramentas

| Ferramenta | O que faz |
|---|---|
| `sympla_status` | Contas configuradas e quantos eventos cada uma enxerga |
| `sympla_eventos` | Lista eventos, com busca e data inicial |
| `sympla_evento` | Dados completos de um evento |
| `sympla_resumo` | Pedidos, ingressos, check-ins, valor bruto e líquido |
| `sympla_pedidos` | Pedidos do evento |
| `sympla_participantes` | Participantes e check-in (e-mail só com `com_email`) |
| `sympla_cupons` | Resultado por cupom de desconto |
| `sympla_get` | GET em qualquer caminho da API v1.6.0 |

## Privacidade

As respostas podem ter nome, e-mail e outros dados de compradores e vão para o modelo de IA que você usa. `sympla_get` e `sympla_evento` devolvem a resposta da API sem filtro. Nunca envie seu `.env` nem dados reais em issues.

## Desenvolvimento

```bash
python3 -m unittest discover -s tests -v
```

Os testes usam dados fictícios e não acessam a internet. Issues e pull requests são bem-vindos.

## Licença

MIT
