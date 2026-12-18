# Mauro Cortes Barbershop

## Diagnóstico temporário de proxies no Render

1. Use o serviço de homologação com a mesma entrada de produção. Confira o Start Command abaixo com `--no-proxy-headers --no-access-log` e mantenha TRUSTED_PROXY_CIDRS inalterado durante a comparação. Sem essas opções o par ASGI pode já ter sido substituído ou aparecer em logs de acesso.
2. Após publicar o código, execute localmente em terminal privado. O script gera os quatro valores para Environment. Não compartilhe a saída nem grave no repositório.

```powershell
$keys = 1..4 | ForEach-Object { [guid]::NewGuid().ToString() }
"PROXY_TRACE_KEYS=" + ($keys -join ",")
"PROXY_TRACE_UNTIL=" + ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + 1800)
"PROXY_TRACE_ENABLED=1"
backend/venv/Scripts/python.exe -c "import secrets; print('PROXY_TRACE_SECRET='+secrets.token_hex(32))"
```

3. Salve e faça o deploy das variáveis. A janela são os 30 minutos anteriores ao timestamp Unix em segundos, incluindo o tempo do deploy. Use segredo exclusivo por rodada e até oito UUIDs minúsculos separados por vírgulas sem espaços. Apenas POST /api/orders com chave selecionada e entrada validada gera evento. O segredo nunca vai para o cliente.
4. No mesmo PowerShell, ajuste a URL. O serviço inexistente provoca 422 antes da reserva da cota ou criação de pedido. Confira a mensagem de serviço inválido. Faça as três primeiras chamadas no Wi-Fi. Depois conecte o computador ao hotspot 5G e execute a quarta.

```powershell
$url = "https://SEU-SERVICO.onrender.com/api/orders"
function Invoke-ProxySample([int]$index, [string]$xff) {
    $headers = @{"Idempotency-Key"=$keys[$index-1]}
    if ($xff) { $headers["X-Forwarded-For"] = $xff }
    $body = '{"customer_name":"Teste","service_ids":["diag_inexistente"],"expected_prices_cents":{"diag_inexistente":1}}'
    try { Invoke-RestMethod -Uri $url -Method Post -Headers $headers -ContentType application/json -Body $body }
    catch { $_.Exception.Response.StatusCode; $_.ErrorDetails.Message }
}
Invoke-ProxySample 1
Invoke-ProxySample 2 "192.0.2.11"
Invoke-ProxySample 3 "198.51.100.12, 203.0.113.13"
# Troque para 5G antes desta linha
Invoke-ProxySample 4
```

5. Filtre Logs por `proxy_trace`. O número sample corresponde à posição do UUID. Comece pelo peer ASGI e siga nearest_first do mais próximo ao mais distante (até 12 entradas, truncated indica corte, xff_fields conta cabeçalhos). trusted reflete apenas a configuração atual. Compare os IDs HMAC na mesma rodada. effective identifica a origem usada no limite. unknown indica origem indeterminada. Com peer não confiável, effective coincide com peer mesmo que haja saltos diferentes. Um salto que varia por rede é uma pista, nunca autorização para confiar nele.
6. Espere effective igual em 1–3 e diferente em 4. Se variar com a falsificação na mesma rede, investigue a entrada antes de liberar. Se continuar compartilhado, confirme com o provedor quais pares e saltos são controlados e como sanitizam XFF. Só então configure CIDRs mínimos confirmados e repita. Não deduza CIDRs dos IDs. Em homologação isolada confirme também o 429 conforme o roteiro de cota abaixo, usando pedidos válidos com UUIDs inéditos a cada tentativa. Repetições idempotentes podem retornar 200 mesmo com cota esgotada.
7. Remova as quatro variáveis PROXY_TRACE_* e faça novo deploy. Repita a amostra 1 e confirme ausência de novos eventos. Descarte o segredo e restrinja os logs existentes até expirar a retenção. Para retirar o código, remova log_proxy_trace, import hmac, argumento trace_key e sua chamada em ip_bucket, restaure ip_bucket(request) em create_order e remova o bloco de diagnóstico e imports json/time adicionados em test_priority.py. Rode a suíte e publique novamente.

O FastAPI serve o site, o painel e a API na mesma origem. O PostgreSQL guarda pedidos, itens, imagens Pix, sessões e limites. O esquema mauro começa vazio. Guarde os SQLite e backups antigos offline. Não há importação automática. Se houver histórico real, reconcilie os saldos e planeje uma importação validada antes da troca. IDs numéricos podem coincidir entre instalações. Novos TXIDs usam 25 caracteres alfanuméricos aleatórios e unicidade no PostgreSQL. Os identificadores MC existentes, imagens e textos permanecem intactos.

## Preparação local

No PowerShell, com Python 3.14, PostgreSQL 16 ou compatível e Edge instalados, execute na raiz. Reutilize o ambiente virtual se já existir.

```powershell
py -3.14 -m venv backend/venv
$p = '.\backend\venv\Scripts\python.exe'
& $p -m pip install -r backend/requirements.txt
& $p -m pip check
$env:Path = "C:\Program Files\PostgreSQL\16\bin;$env:Path"
& $p backend/run_tests.py
```

O executor inicia um cluster SCRAM temporário em loopback, usa uma base nova por suíte e encerra o cluster ao final. Não aponte as suítes para bases existentes. Para desenvolvimento com Uvicorn, configure backend/.env privado com as variáveis do exemplo, APP_ENV=development e COOKIE_SECURE=false. Apenas 127.0.0.1 em desenvolvimento dispensa TLS. Para testar o site localmente use uma base separada já migrada e Pix fictício.

```powershell
& $p -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
```

## Supabase Free e contas

1. Crie projeto dedicado, mantenha a Data API desabilitada, ative SSL Enforcement e baixe a CA em Database Settings. Em Connect escolha Session pooler IPv4 na porta 5432. Use o hostname exato do painel. Evite IP literal e modo Transaction. Mantenha certificado e segredos fora do repositório.
2. Configure a sessão local abaixo com valores do painel. Use psql com senha interativa. A versão dos utilitários de backup deve ser compatível com a do servidor, de preferência a mesma versão principal.

```powershell
$env:PGHOST='aws-0-regiao.pooler.supabase.com'
$env:PGPORT='5432'
$env:PGUSER='postgres.projeto_ficticio'
$env:PGDATABASE='postgres'
$env:PGSSLMODE='verify-full'
$env:PGSSLROOTCERT='C:\privado\supabase.crt'
psql -X -W
```

3. No psql, confira a conexão TLS e crie o papel uma vez. Gere senha exclusiva em um gerenciador. O comando de senha solicita entrada oculta.

```sql
\conninfo
CREATE ROLE mauro_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 6;
\password mauro_app
\q
```

4. No PowerShell, rode a migração e crie uma conta por barbeiro. Em cada prompt oculto de manutenção cole a URI privada do proprietário como postgresql://postgres.projeto_ficticio:SENHA_CODIFICADA@aws-0-regiao.pooler.supabase.com:5432/postgres sem parâmetros. Codifique caracteres especiais da senha em percent-encoding localmente. Não use sites de conversão. Nunca passe URI como argumento. Cada barbeiro deve escolher senha exclusiva de 12 ou mais caracteres em terminal confiável sob supervisão do responsável. O utilitário usa Argon2 e recusa usuários existentes.

```powershell
& $p backend/migrate.py
& $p backend/create_admin.py
& $p backend/create_admin.py
```

Faça backup antes de cada atualização. Adicione arquivos SQL numerados em backend/migrations sem editar versões aplicadas. O executor usa transação e bloqueio e reaplica os grants. O Render recebe somente o papel mauro_app, sem gestão de administradores ou DDL no esquema. Confira permissões herdadas de PUBLIC, especialmente CREATE em public, e não compartilhe o projeto com outras aplicações.

## Render Free

O Render [desaconselha Free para produção](https://render.com/docs/free). Há suspensão após inatividade e demora na primeira requisição. O banco gratuito também pode pausar. Antes de atender, abra o site e confirme /api/health/db. Mantenha uma rotina manual de contingência e reconciliação.

1. Revise o diff e o histórico reescrito antes de publicar manualmente no GitHub. Não mescle a main local antiga. No Render selecione New > Web Service, conecte a branch publicada com a migração, escolha Python 3, Free, região próxima ao banco, Root Directory vazio e Auto-Deploy Off.
2. Build Command `python -m pip install -r backend/requirements.txt`.
3. Start Command `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT --workers 1 --no-proxy-headers --no-access-log`. Health Check Path `/api/health`.
4. Em Environment > Secret Files crie supabase.crt com a CA em PEM. Defina PYTHON_VERSION=3.14.3, APP_ENV=production, COOKIE_SECURE=true, PGSSLROOTCERT=/etc/secrets/supabase.crt, PUBLIC_ORDER_LIMIT=10 e PUBLIC_ORDER_WINDOW_SECONDS=600. Em DATABASE_URL privada use a URI do Session pooler com usuário mauro_app.projeto_ficticio e senha própria codificada, sem query string. Configure os três campos Pix somente no ambiente privado e com autorização do responsável.
5. Deixe TRUSTED_PROXY_CIDRS vazio até confirmar os endereços de entrada com o provedor. Nesse modo a cota é compartilhada pelo IP do proxy. Para diferenciar clientes, liste apenas redes de proxies verificadas, separadas por vírgula, incluindo saltos intermediários confiáveis. Não use * ou rotas universais, faixas de saída ou toda a rede privada. A aplicação percorre X-Forwarded-For da direita para a esquerda a partir do par TCP e para no primeiro IP externo. Valide com duas redes e cabeçalho adulterado antes de liberar. Não registre IPs ou cabeçalhos para depuração.
6. Confira HTTPS, saúde, catálogo, /admin.html, login distinto e logout. Verifique persistência após reiniciar o serviço. Não faça cobranças de teste em produção. Se TLS falhar, confira hostname e CA segundo a [documentação do Supabase](https://supabase.com/docs/guides/database/psql). Nunca reduza a validação.

### Saúde e diagnóstico

Configure somente `/api/health` no Render. Responde 200 quando o processo responde, inclusive durante uma queda do banco. Para verificar acesso às tabelas use `/api/health/db` separadamente. A sonda não espera vaga, limita a conexão a 2 s e a consulta a 800 ms. DNS e transporte podem acrescentar latência. Em indisponibilidade, essa sonda e operações que precisam do banco podem retornar 503. O catálogo continua independente.

Em caso de 503, compare horário, status das duas sondas e evento do servidor. `postgres unavailable` traz o tipo da exceção e SQLSTATE, quando disponível. `pix generation failed` aponta a etapa do QR. Não copie dados de clientes, URIs, cookies, chaves ou corpos de requisição em diagnósticos. Se a resposta de uma emissão se perder, confira os pendentes antes de emitir outra. Na mesma aba mantenha os dados e a conta para repetir a chave original. A aplicação não reenvia automaticamente.

No Windows, preserve SystemRoot ao montar um ambiente de teste. No ensaio isolado com o ambiente apagado, a 126ª emissão falhou ao abrir a conexão porque libpq não conseguiu gerar o nonce SCRAM. Com apenas SystemRoot restaurado, passaram as 150 emissões. O executor normal mantém as variáveis do sistema. Esse resultado local não explica automaticamente um 503 remoto. Para distinguir falhas de conexão, configuração, transação ou commit, consulte os campos phase, reason e elapsed_ms junto com a operação e o SQLSTATE. Uma falha de commit pode deixar o resultado incerto. Confira os pendentes antes de repetir a operação.

### Homologar o proxy em duas redes

1. Use um serviço de homologação com base descartável e Pix fictício. Configure temporariamente PUBLIC_ORDER_LIMIT=1 e PUBLIC_ORDER_WINDOW_SECONDS=120. Mantenha --no-proxy-headers. Não colete nem publique endereços IP.
2. Em Wi-Fi, gere uma cobrança fictícia e inicie um novo atendimento com outra chave. Espere 201 e depois 429. Recuperar o mesmo pedido retorna 200 e não mede a cota.
3. Dentro da janela, use um segundo aparelho em rede móvel com Wi-Fi e VPN desligados. Uma nova emissão deve retornar 201 e a seguinte 429. Repita após expirar a janela, invertendo as redes. Se ambas forem bloqueadas juntas, podem estar compartilhando o proxy. Se a mesma rede obtiver emissões adicionais, investigue a estabilidade da origem.
4. Com a cota esgotada, confirme em homologação que variar um X-Forwarded-For não confiável não libera outra emissão. Só habilite TRUSTED_PROXY_CIDRS para os saltos de entrada confirmados pelo provedor. Repita as medições após qualquer mudança. Restaure 10 e 600. Não use os testes para inferir ou autorizar faixas de rede.

### Integridade após migrar

A migração 002 exige datas e autoria coerentes em inserções e atualizações. Referência bancária continua opcional. Se aparecer aviso de histórico, os dados anteriores foram mantidos sem inventar datas ou operadores. Concilie os registros com comprovantes antes de validar a restrição como proprietário com `ALTER TABLE mauro.orders VALIDATE CONSTRAINT orders_financial_state`. Não marque a homologação como concluída enquanto houver divergências.

O migrador retira concessões PUBLIC das tabelas e sequências do esquema dedicado mauro e verifica privilégios efetivos de mauro_app, inclusive CREATE nos esquemas mauro e public. Se falhar, confira a propriedade e os grants no projeto dedicado com o responsável antes de repetir. Não conceda privilégios extras ao papel da aplicação. As ferramentas de manutenção sempre exigem TLS com CA válida, inclusive se apontadas a um servidor local. O executor descartável usa sua própria configuração isolada.

## Backup e restauração gratuitos

Com as variáveis PG acima e a conta de manutenção, use uma pasta privada criptografada fora do projeto. Faça cópia diária e antes de mudanças, guarde uma segunda cópia criptografada offline e teste a restauração periodicamente. O arquivo contém dados pessoais, QR, hashes e sessões. O formato custom não cifra o conteúdo.

```powershell
$file = "C:\privado\mauro-$(Get-Date -Format yyyyMMdd-HHmmss).dump"
pg_dump -W -Fc -n mauro -f $file
if ($LASTEXITCODE -ne 0) { throw 'Backup falhou' }
pg_restore --list $file
Get-FileHash $file -Algorithm SHA256
```

Para restaurar, prepare um destino **vazio e isolado**. Reconfigure PGHOST, PGUSER, PGDATABASE e CA para esse destino. Verifique o hash e confirme a identidade do destino com psql antes de continuar. Crie o papel como acima. Não use --clean.

```powershell
pg_restore -W -e -1 --no-owner --no-acl -d $env:PGDATABASE $file
if ($LASTEXITCODE -ne 0) { throw 'Restauração falhou' }
& $p backend/migrate.py
psql -X -W -c "SELECT status,count(*),sum(total_cents) FROM mauro.orders GROUP BY status"
```

Informe a URI do destino à migração. Compare totais e contagens com o fechamento, confira QR e histórico, invalide sessões restauradas com `DELETE FROM mauro.login_sessions` somente no destino isolado e revise as contas. Antes de uma troca real suspenda escritas, reconcilie pagamentos posteriores ao backup e verifique as sequências e a correspondência entre pedidos, TXIDs e comprovantes. Só então atualize os segredos do serviço.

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
  Os registros persistem no PostgreSQL. A limpeza de registros expirados ocorre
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
