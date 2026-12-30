# Guia do servidor (Windows Server, rede interna)

Arquitetura: **navegador → Caddy (HTTPS, porta 443) → Waitress (127.0.0.1:8000) → Django → PostgreSQL (127.0.0.1:5432)**.
Só o Caddy aparece na rede. O banco e o sistema ficam fechados dentro do servidor.

> Faça primeiro um ensaio num computador de teste. Os scripts do Windows (`instalar_servicos.ps1`) não puderam ser executados por quem os escreveu: confira cada passo na primeira instalação.

## 1. Programas (todos gratuitos)
1. **Python** (a mesma versão usada no desenvolvimento), marcando "Add to PATH".
2. **PostgreSQL 16** (https://www.postgresql.org/download/windows/). Guarde a senha do usuário `postgres`.
3. **Caddy** (https://caddyserver.com/download) e **NSSM** (https://nssm.cc). Coloque `caddy.exe` e `nssm.exe` em `C:\ferramentas`.

## 2. Banco de dados (PowerShell como Administrador)
```powershell
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -c "CREATE USER frequencia WITH PASSWORD 'SENHA-FORTE' CREATEDB;"
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -c "CREATE DATABASE frequencia OWNER frequencia;"
```
(`CREATEDB` é necessário só para o teste de restauração, que usa um banco temporário.)
O PostgreSQL deve escutar apenas em `localhost` (padrão). Não libere a porta 5432 no firewall.

## 3. Sistema
```powershell
cd C:\frequencia
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-servidor.txt
Copy-Item .env.exemplo .env      # edite o .env (abaixo)
```
Gerar a `SECRET_KEY` e a `BACKUP_CHAVE`:
```powershell
python -c "import secrets; print(secrets.token_urlsafe(64))"
python manage.py gerar_chave_backup
```
No `.env`: `PRODUCAO=True`, `DEBUG=False`, `ALLOWED_HOSTS` e `CSRF_TRUSTED_ORIGINS` com o nome do servidor, dados do banco, `BACKUP_DIR` (**outro disco ou pasta de rede**), `PG_BIN`.
**Guarde uma cópia da `BACKUP_CHAVE` fora do servidor** (cofre de senhas ou papel em local seguro). Sem ela, nenhum backup abre.

```powershell
python manage.py migrate
python manage.py loaddata equipes codigos
python manage.py criar_perfis
python manage.py collectstatic --noinput
python manage.py createsuperuser
python manage.py check --deploy
```
Depois crie os usuários (Elaborador, Conferente, Comandante, Administrador) no `/admin/` e importe os funcionários reais com `importar_funcionarios`.

## 4. HTTPS interno e serviços
1. Edite `servidor\Caddyfile` e troque `frequencia.empresa.local` pelo nome real. Esse nome precisa resolver para o IP do servidor (DNS interno ou arquivo `hosts` dos computadores).
2. Execute `servidor\instalar_servicos.ps1` (ajuste os caminhos no topo). Ele cria os serviços `FrequenciaSistema` e `FrequenciaCaddy`, libera a porta 443 só para a rede local e agenda o backup diário (02:00) e o teste de restauração semanal (domingo 03:00).
3. **Certificado:** o Caddy cria uma autoridade interna. Cada computador precisa confiar nela uma vez, senão o navegador avisa "conexão não segura". Copie `root.crt` (em `C:\Windows\System32\config\systemprofile\AppData\Roaming\Caddy\pki\authorities\local\`, ou a pasta equivalente do usuário que roda o serviço) e instale em "Autoridades de Certificação Raiz Confiáveis" (via GPO, se houver domínio).
4. Teste: `https://frequencia.empresa.local` num computador da rede.

## 5. Backups
| Comando | O que faz |
|---|---|
| `python manage.py backup_banco` | cria o backup criptografado em `BACKUP_DIR` e aplica a retenção (60 dias; sempre mantém os 7 mais recentes) |
| `python manage.py verificar_backup` | **teste de restauração**: restaura o mais recente num banco temporário e confere as contagens |
| `python manage.py restaurar_backup ARQUIVO --confirmo frequencia` | restaura sobre o banco real (pare o serviço antes) |

Faça o teste de restauração uma vez na instalação e confira os totais. Um backup nunca testado não é garantia.
Para recuperar após desastre: instale tudo de novo (itens 1 a 4), coloque o `.env` com a **mesma `BACKUP_CHAVE`**, rode `migrate` e depois `restaurar_backup`.

## 6. Auditoria
Em `/admin/` → "Registros de auditoria": entradas, saídas, tentativas erradas (com o IP do computador) e downloads de planilhas. Os fechamentos e reaberturas ficam em "Eventos de fechamento". Também há o arquivo `logs\sistema.log`. Nada disso pode ser alterado ou apagado pelo painel.

## 7. Atualizações do sistema
```powershell
Stop-Service FrequenciaSistema
python manage.py backup_banco
# copie os arquivos novos
pip install -r requirements-servidor.txt
python manage.py migrate
python manage.py collectstatic --noinput
Start-Service FrequenciaSistema
```

## 8. Lista de verificação de segurança
- [ ] `DEBUG=False`, `PRODUCAO=True`, `check --deploy` sem erros
- [ ] `.env` só legível por administradores do servidor (botão direito → Segurança)
- [ ] Porta 5432 e 8000 **não** liberadas no firewall; só a 443, para a rede local
- [ ] 2FA ativado para Elaborador, Conferente, Administrador (e, de preferência, Comandante)
- [ ] Backup diário criado em outro disco; teste de restauração feito
- [ ] Cópia da `BACKUP_CHAVE` guardada fora do servidor
- [ ] Windows Update ativo e servidor sem acesso direto da internet
