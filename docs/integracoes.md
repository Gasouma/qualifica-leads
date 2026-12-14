# Integrações opcionais

Tudo aqui é opcional e liga apenas por variável de ambiente (no `.env` local ou nas variáveis do serviço). Sem a variável, a integração fica desligada e o CRM continua funcionando com SQLite + exportação para Excel/CSV.

O lead é enviado a cada atualização (cada dado novo, cálculo da nota e agendamento). Nos dois destinos a chave é o campo **ID**: o mesmo lead é atualizado, não duplicado. Falhas só vão para o log e nunca derrubam o atendimento.

## Aviso de lead quente no Telegram

1. No Telegram, fale com o `@BotFather`, crie um bot (`/newbot`) e copie o token.
2. Mande uma mensagem qualquer para o bot e abra `https://api.telegram.org/bot<TOKEN>/getUpdates` para ver o `chat.id`.
3. Defina `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`.

O aviso sai uma única vez por lead, no momento em que ele entra na faixa quente (nota 70 ou mais).

## Google Sheets (via Apps Script, grátis)

1. Crie uma planilha e, na primeira linha, os cabeçalhos: `ID, Criado em, Nome, Empresa, Segmento, Cidade, Conta de luz, Prazo (meses), Quem decide, Imóvel, Contato, Nota, Faixa, Status, Contato combinado`.
2. Menu **Extensões > Apps Script**, cole o código abaixo e salve.
3. **Implantar > Nova implantação > App da Web**, executar como "Eu" e acesso para "Qualquer pessoa". Copie a URL `.../exec`.
4. Defina `GOOGLE_SHEETS_WEBHOOK_URL` com essa URL. Trate a URL como segredo: quem a tem consegue gravar na planilha.

```javascript
function doPost(e) {
  var d = JSON.parse(e.postData.contents);
  var aba = SpreadsheetApp.getActiveSheet();
  var cab = aba.getRange(1, 1, 1, aba.getLastColumn()).getValues()[0];
  var linha = cab.map(function (c) { return d[c] === undefined ? "" : d[c]; });
  var ids = aba.getLastRow() > 1 ? aba.getRange(2, 1, aba.getLastRow() - 1, 1).getValues().flat() : [];
  var i = ids.indexOf(d.ID);
  if (i >= 0) aba.getRange(i + 2, 1, 1, linha.length).setValues([linha]);
  else aba.appendRow(linha);
  return ContentService.createTextOutput("ok");
}
```

## Airtable (plano gratuito)

1. Crie uma base e uma tabela (ex.: `Leads`) com os mesmos campos acima. `ID` e `Nota` como número; `Faixa` e `Status` podem ser texto.
2. Em [airtable.com/create/tokens](https://airtable.com/create/tokens), crie um token pessoal com os escopos `data.records:write` e `schema.bases:read` apenas para essa base.
3. Defina `AIRTABLE_TOKEN`, `AIRTABLE_BASE_ID` (começa com `app`) e `AIRTABLE_TABELA` (o nome da tabela).

A gravação usa o upsert da API do Airtable com o campo `ID` como chave.

## Privacidade

As integrações recebem o contato **completo** do lead (é o CRM do dono do negócio). O mascaramento de contato vale só para as telas e downloads do demonstrativo público (`CRM_MASCARAR_CONTATO=1`, o padrão). Em produção, proteja a página `/crm` (por exemplo, com autenticação no proxy) antes de definir `CRM_MASCARAR_CONTATO=0`.
