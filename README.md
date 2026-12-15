# Qualificação de leads — atendimento que separa quem vai comprar de quem só está olhando

Um assistente de conversa para o site e o WhatsApp da sua empresa que atende todo contato na hora, descobre se ele tem perfil de compra e entrega ao time comercial uma lista priorizada, com a nota e o motivo de cada ponto. O vendedor passa a ligar primeiro para quem está pronto para fechar.

> Demonstração com uma empresa **fictícia** (Solar Prisma, energia solar para empresas). Todos os dados são inventados. **Demo ao vivo:** https://qualifica-leads-solar-prisma.onrender.com (o primeiro acesso pode levar até 1 minuto).

![Demonstração](docs/demo.gif)

## A dor

- Contatos chegam a qualquer hora e o primeiro retorno demora. Quem pesquisa várias empresas fecha com a que responde primeiro.
- O time comercial gasta o dia com curiosos e contatos sem orçamento, e o cliente quente esfria na fila.
- As informações ficam espalhadas em conversas de WhatsApp e ninguém sabe quantos leads há de verdade no funil.

## A solução

O assistente conversa de forma natural (sem formulário de 15 campos), coleta o que importa, calcula uma **nota de 0 a 100 por regras fixas** e grava tudo num CRM. Leads quentes disparam um aviso para a equipe.

- **Conversa natural**, uma ou duas perguntas por vez, no chat do site ou no WhatsApp.
- **Coleta:** nome, empresa, segmento, cidade, conta de luz média, prazo para fechar, quem decide, se o imóvel é próprio e contato.
- **Pontuação BANT simplificada, transparente:** orçamento (30), autoridade (25), necessidade (25) e prazo (20). Faixas: **quente** (70+), **morno** (40 a 69), **frio** (abaixo de 40). Cada ponto tem o motivo registrado, e você ajusta as regras em um arquivo (`app/pontuacao.py`).
- **A nota não vem da IA.** O modelo só conversa e chama ferramentas; quem pontua é o código, então a mesma conversa sempre dá a mesma nota e dá para explicar a qualquer vendedor.
- **CRM incluso:** painel "CRM ao vivo" ao lado da conversa (leads chegando, selo quente/morno/frio e funil), página `/crm` com tabela, filtros, explicação da nota e **download em Excel e CSV**.
- **Aviso de lead quente** por Telegram (opcional) e **envio para Google Sheets ou Airtable** gratuito (opcional), veja [docs/integracoes.md](docs/integracoes.md).
- **Agenda o contato:** o cliente combina dia, período e canal, e o lead passa para "contato agendado".

## Como funciona

```mermaid
flowchart LR
    A[Cliente no site] --> C[FastAPI]
    B[Cliente no WhatsApp] --> C
    C --> D[Agente com ferramentas]
    D <--> G[LLM: Gemini ou Ollama]
    D -->|registrar_dados| E[(CRM SQLite)]
    D -->|calcular_pontuacao| P[Regras BANT<br/>pontuacao.py]
    P --> E
    D -->|agendar_contato| E
    E --> F[Painel ao vivo, /crm, Excel/CSV]
    E -.-> H[Telegram, Google Sheets, Airtable]
```

| Faixa | Nota | Exemplo |
|---|---|---|
| Quente | 70 a 100 | Indústria, conta de R$ 24.500, decide sozinha, fecha em 1 mês |
| Morno | 40 a 69 | Escola, conta de R$ 6.900, decide com a diretoria, fecha em 9 meses |
| Frio | 0 a 39 | Escritório pequeno, conta de R$ 900, só pesquisando |

Sem contato válido, a nota fica limitada a 69: o vendedor não teria como retornar.

## Privacidade (LGPD)

- Aviso de demonstração na tela; o assistente **não pede nem aceita CPF/CNPJ** (a ferramenta recusa).
- Botão **"Apagar meus dados"** na conversa apaga o lead e o histórico na hora.
- Leads criados por visitantes são apagados automaticamente após 24 h (`RETENCAO_HORAS`); só os 15 leads de exemplo ficam.
- No demonstrativo público os contatos aparecem mascarados nas telas e nos downloads.
- Chaves e senhas ficam só em variáveis de ambiente, nunca no código.

## Para quem é

Empresas de serviços B2B que vendem projetos de ticket médio ou alto e recebem contatos pelo site ou WhatsApp: energia solar, climatização, segurança eletrônica, software, consultorias, indústrias com representantes, imobiliárias comerciais. Os textos, os campos e as regras de pontuação são adaptados ao seu negócio.

## Preço sugerido

**A partir de R$ 1.000 + mensalidade.** O valor inicial cobre a adaptação das perguntas e das regras ao seu negócio, a instalação e a configuração do CRM e dos avisos. A mensalidade cobre a hospedagem, o acompanhamento e os ajustes. O valor final depende de integrações (WhatsApp oficial, seu CRM atual) e do volume de atendimentos.

## Como rodar

```powershell
cd qualifica-leads
powershell -ExecutionPolicy Bypass -File scripts\rodar_local.ps1   # abre em http://localhost:8000
```

Por padrão roda com um assistente de regras (`LLM_PROVIDER=fake`), sem rede e sem chave. Para usar o Gemini (camada gratuita), copie `.env.example` para `.env` e preencha:

```
LLM_PROVIDER=gemini
GEMINI_API_KEY=...        # crie em aistudio.google.com/apikey
```

O botão **"Ver uma conversa de exemplo"** reproduz um atendimento completo. Há também Ollama (`LLM_PROVIDER=ollama`) para rodar com modelo local.

Testes: `pip install -r requirements-dev.txt` e `python -m pytest -q` (90 testes: pontuação e casos de borda, ferramentas, API com LLM fake, exportação Excel, conversa completa, integrações, WhatsApp).

Publicação gratuita: `render.yaml` (Render) e `Dockerfile` prontos, mais um workflow que mantém o serviço acordado (o GitHub pausa crons após 60 dias sem commits).

## Tecnologias

Python 3.12, FastAPI, SQLite, openpyxl (Excel), Google Gemini (ou Ollama) com tool calling, HTML/CSS/JS puro, pytest, Docker.

## Limitações do demonstrativo

- Sessões e limite de uso ficam em memória (reiniciar o serviço zera as conversas; no plano gratuito o disco também é efêmero e o CRM volta aos leads de exemplo).
- A extração de dados depende do modelo; por isso o CRM valida cada campo e recusa o que for inválido.
- A conta de luz é auto declarada: a nota indica prioridade comercial, não substitui o estudo técnico.

## Contato

**Gabriel Martins** — WhatsApp (27) 99994-1688 — sgabrielm2001@hotmail.com

**[Quer um assim? Fale com Gabriel](https://wa.me/5527999941688)**

## Licença

Código disponível apenas para visualização e avaliação (veja [LICENSE](LICENSE)).
