# Mauro Cortes Barbershop

O FastAPI serve a API e as páginas HTML, CSS e JavaScript puro na mesma origem.
O catálogo de serviços e preços está em `backend/main.py`. O servidor calcula os
totais em centavos e grava pedidos, itens, imagens Pix, administradores, sessões
e limites no SQLite em `backend/barbershop.db`.

O cliente monta o carrinho e recebe o QR Code Pix estático e o Pix Copia e Cola
da mesma emissão. Em caso de bloqueio da área de transferência, selecione o
texto para copiar manualmente. Cobranças antigas sem texto salvo mantêm apenas
o QR original. O painel mostra apenas o QR e permite emitir cobranças por serviços com desconto ou por valor avulso, consultar
pendências, conferir pagamentos e consultar o histórico. O recebimento é **manual**.

## Estrutura do projeto

| Caminho | Responsabilidade |
| --- | --- |
| `index.html`, `admin.html` | Site público e painel dos barbeiros |
| `css/style.css`, `css/admin.css` | Estilos responsivos de cada interface |
| `js/script.js` | Catálogo, carrinho e carrossel manual de dez fotos |
| `js/payments.js` | Emissão pública, cópia do Pix e recuperação na mesma aba |
| `js/admin.js` | Sessão, cobranças, conferência, pendências e histórico |
| `imgs/` | Marca, ícones, serviços e fotos do portfólio |
| `backend/main.py` | Rotas FastAPI, segurança, catálogo, transações e migrações SQLite |
| `backend/pix.py` | Geração local do BR Code e da imagem PNG |
| `backend/create_admin.py` | Criação interativa de contas administrativas |
| `backend/.env.example`, `backend/requirements.txt` | Configuração fictícia e dependências |
| `backend/test_*.py` | Sete suítes de regressão com dados temporários |

## Instalação e execução local

Use PowerShell na raiz do projeto. A versão testada foi Python 3.14.3.
Em uma instalação nova, crie um ambiente virtual em `backend/venv` pelo gerenciador
de ambientes da IDE usando Python 3.14. Se o ambiente já existir, reutilize-o.
Para instalar as dependências em uma instalação nova e conferir a compatibilidade, execute

```powershell
.\backend\venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
.\backend\venv\Scripts\python.exe -m pip check
```

### Configuração do ambiente

Prepare a configuração local sem sobrescrever um arquivo existente.

```powershell
if (-not (Test-Path -LiteralPath .\backend\.env)) {
    Copy-Item -LiteralPath .\backend\.env.example -Destination .\backend\.env
}
```

| Variável | Desenvolvimento | Produção |
| --- | --- | --- |
| `APP_ENV` | `development` | `production` |
| `COOKIE_SECURE` | `false` para HTTP local | `true` com HTTPS |
| `PUBLIC_ORDER_LIMIT` | 10 novas emissões por IP | Ajuste ao volume legítimo |
| `PUBLIC_ORDER_WINDOW_SECONDS` | 600 segundos | Use um inteiro positivo |

Configure também as [variáveis do recebedor](#recebedor-e-conciliação-pix).
As variáveis do processo têm precedência sobre o arquivo. Reinicie após alterações.
Nunca versione o arquivo privado, bancos, backups ou o ambiente virtual.

A importação da aplicação cria ou atualiza o esquema, inclusive ao criar um
administrador. Faça backup antes de usar uma versão nova com dados existentes.

### Administrador

```powershell
.\backend\venv\Scripts\python.exe .\backend\create_admin.py
```

Informe um usuário único de até 80 caracteres e uma senha exclusiva de pelo
menos 12 caracteres. Confirme a senha no terminal. O utilitário armazena um hash
Argon2 e não substitui contas existentes. Revise as contas antes da publicação.
O painel usa sessão de oito horas, cookie HttpOnly e SameSite Strict, verificação
CSRF nas alterações autenticadas e bloqueio de login por IP e usuário.

### Servidor

```powershell
.\backend\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

- [Site](http://127.0.0.1:8000/)
- [Painel](http://127.0.0.1:8000/admin.html)
- [Saúde da API](http://127.0.0.1:8000/api/health)
- [Documentação em desenvolvimento](http://127.0.0.1:8000/docs)

Use Ctrl+C para encerrar. Abra as páginas pelo servidor.

## Recebedor e conciliação Pix

Configure os valores reais apenas no ambiente privado de operação.

| Variável | Valor esperado |
| --- | --- |
| `PIX_KEY` | Chave cadastrada no banco. Prefira uma chave aleatória UUID minúscula. Também são aceitos e-mail minúsculo, telefone internacional com + e CPF ou CNPJ numérico válido sem pontuação. |
| `PIX_RECEIVER_NAME` | Nome do recebedor, até 25 caracteres após normalização. |
| `PIX_RECEIVER_CITY` | Cidade, até 15 caracteres após normalização. |

Os exemplos são fictícios. A chave faz parte do conteúdo legível do QR.
O sistema gera BR Code com valor e TXID localmente, sem consultar o banco.
Antes da liberação, confira o favorecido, a instituição e o valor na tela de
leitura do aplicativo bancário. Cancele antes de autorizar qualquer transferência.

Confira o crédito efetivo no extrato do Inter e a correspondência do pedido,
valor e cliente antes de aceitar. Marque a caixa de conferência do recebimento.
A referência bancária é opcional. Sem ela, cabe ao barbeiro conferir se o crédito
já foi usado em outro atendimento. A API exige `receipt_verified: true` e
`expected_total_cents` como inteiro positivo em centavos. Se o valor mudar, a API responde 409 e o administrador deve
conferir o pedido atualizado. Referências repetidas são recusadas após normalização.
Uma recusa local não cancela um QR estático salvo, não impede uma nova transferência
e não executa estorno. A troca da chave não altera imagens já emitidas.
Concilie cobranças anteriores ao trocar de conta.

Pendências e histórico usam páginas de 25 registros. Os indicadores abrangem
todas as páginas e excluem recusados. O total recebido soma apenas pedidos pagos.

## Limites e recuperação

- `PUBLIC_ORDER_LIMIT=10` e `PUBLIC_ORDER_WINDOW_SECONDS=600` são valores
  iniciais ajustáveis, inteiros positivos. A janela é móvel por IP. Novas
  emissões públicas além do limite recebem HTTP 429 e `Retry-After` em segundos.
  Os registros persistem no SQLite. A limpeza de registros expirados ocorre
  em novas emissões bem-sucedidas e preserva todos os pedidos e cobranças.
- Clientes de uma rede compartilhada podem consumir a mesma cota. IPs variáveis
  ou distribuídos reduzem a eficácia. Monitore o volume e ajuste a política.
  Limite também tráfego e tempo de leitura no proxy. O backend limita corpos
  de escrita a 32 KiB, inclusive sem Content-Length.
- A recuperação com a mesma chave e o mesmo conteúdo continua disponível
  durante o bloqueio. O navegador usa sessionStorage e memória. Se a resposta
  da emissão se perder, mantenha a aba e os mesmos dados e tente recuperar a
  operação. Antes de iniciar outra cobrança, confira os pendentes. Fechar a
  aba ou mudar os dados pode perder a associação com a operação anterior.
- O catálogo público tem tempo limite de 10 s. Emissões públicas e chamadas
  administrativas usam 15 s. Um tempo limite não desfaz uma gravação no
  servidor. Após falha ao confirmar ou recusar, confira pendências e histórico.
  Essas ações não são repetidas automaticamente.

## Testes isolados

Execute na raiz com o ambiente virtual. Os testes usam cópias temporárias,
dados fictícios e SQLite isolado. Os dois testes de interface exigem Edge
instalado no Windows. Se necessário, configure `EDGE_BIN` com o caminho do executável.

```powershell
$p = '.\backend\venv\Scripts\python.exe'
& $p -B backend/test_login.py
& $p -B backend/test_pix.py
& $p -B backend/test_manual.py
& $p -B backend/test_payments.py
& $p -B backend/test_priority.py
& $p -B backend/test_public.py --browser
& $p -B backend/test_admin_browser.py
```

## Hospedagem e segurança

Monte a distribuição com as duas páginas, `js/`, `css/`, os recursos de `imgs/`,
os três módulos Python e as dependências de `backend/requirements.txt`.
Não distribua a pasta `.git`, o ambiente virtual local, arquivos de editor,
caches, testes ou cópias de bancos com o código. Provisione separadamente os
dados persistentes e as variáveis privadas. Execute os testes antes da publicação.

Use hospedagem com processo Python persistente, disco local durável e gravável
para o banco e seus arquivos auxiliares. Mantenha uma instância com acesso ao
mesmo arquivo SQLite. Publicar somente os arquivos estáticos deixa a API indisponível.
Sirva apenas as rotas da aplicação, nunca a raiz do repositório.

Defina `APP_ENV=production` e `COOKIE_SECURE=true`. A produção rejeita a
inicialização sem o cookie seguro e desabilita Swagger, ReDoc e OpenAPI.
Configure HTTPS no proxy reverso, redirecione HTTP e impeça acesso externo
direto ao Uvicorn. O cookie seguro depende do HTTPS real.

O aplicativo usa o endereço fornecido pelo servidor ASGI. Atrás de proxy,
configure o proxy para substituir os cabeçalhos de encaminhamento recebidos
do cliente. Habilite `--proxy-headers` com `--forwarded-allow-ips` restrito aos
endereços reais dos proxies confiáveis. Nunca use confiança irrestrita.
Com o proxy no mesmo host e origem em loopback, por exemplo, use
`--proxy-headers --forwarded-allow-ips 127.0.0.1` no lugar de `--no-proxy-headers`.
Sem encaminhamento confiável, todos os clientes podem compartilhar a cota do proxy.

As respostas administrativas usam no-store. O servidor bloqueia incorporação
em frames, desativa detecção de tipo de conteúdo e restringe o envio de Referer
à mesma origem. Preserve essas políticas no proxy e não armazene a API em cache.
O frontend utiliza fontes do Google, imagens locais e QR Codes em data URLs.

## Backup e restauração

1. Antes de migrar e em intervalos regulares, interrompa todas as gravações e
   encerre a aplicação de forma limpa. Para backup online, use uma ferramenta
   compatível com a API de backup do SQLite.
2. Com o banco fechado e consistente, mantenha uma cópia protegida fora do
   diretório público e do repositório. Preserve arquivos auxiliares necessários
   à recuperação. Proteja também a configuração do recebedor separadamente.
3. Teste a restauração em ambiente isolado. Verifique a integridade do SQLite,
   os totais, o histórico e as pendências antes de substituir a base operacional.
4. Antes de voltar a emitir, concilie com o extrato as operações posteriores ao
   backup. Uma restauração antiga pode reverter pedidos, sessões e identificadores.

## Autor

**Breno Barros** — Backend & Software Engineering
- **LinkedIn:** [linkedin.com/in/brenobarrosdev](https://linkedin.com/in/brenobarrosdev)
- **GitHub:** [@brenowz](https://github.com/brenowz)
