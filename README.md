# Controle de Frequência

[![CI](https://github.com/Robson-Rosa/controle-frequencia/actions/workflows/ci.yml/badge.svg)](https://github.com/Robson-Rosa/controle-frequencia/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![Django](https://img.shields.io/badge/django-6.1-0c4b33)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)

Sistema web seguro para registrar a frequência mensal de equipes em escala de serviço e calcular, de forma automática e auditável, o **direito à folga mensal** de cada funcionário.

> **English summary.** A Django web application that replaces error-prone attendance spreadsheets. Supervisors fill a monthly grid per team; a pure, fully tested rules engine computes attendance indices and monthly day-off entitlements (one day off for every 14 twelve-hour shifts); a review/close workflow with an immutable audit trail locks each month; the system generates the official XLSX/CSV reports. Security-first: mandatory login, TOTP two-factor authentication for privileged roles, lockout after failed attempts, encrypted backups, production deployment on Windows Server behind Caddy (HTTPS) with PostgreSQL. 258 automated tests.

## Por que este projeto existe

Em muitas organizações a frequência de 80 a 100 pessoas é controlada em planilhas copiadas de mês em mês. Um erro de digitação muda o direito à folga de alguém e ninguém percebe. Este sistema resolve isso com três ideias:

1. **Uma única fonte de verdade**: o lançamento diário fica no banco de dados, e as planilhas oficiais são geradas a partir dele.
2. **Regras em código testado**: o cálculo do direito à folga fica em um módulo puro (`frequencia/regras.py`), sem banco nem tela, coberto por testes.
3. **Controle de quem fez o quê**: cada mês passa por elaboração, conferência e fechamento, por pessoas diferentes, e tudo fica registrado.

## Capturas de tela

Todos os dados abaixo são fictícios.

| Login | Painel inicial |
| --- | --- |
| ![Login](docs/img/01-login.png) | ![Painel](docs/img/02-painel.png) |

**Grade de lançamento por equipe**, com índices recalculados na hora:

![Grade de lançamento](docs/img/04-grade.png)

**Fechamento do mês**, com pontos de atenção antes de conferir e fechar:

![Fechamento](docs/img/05-fechamento.png)

## Funcionalidades

- **Lançamento em grade**: uma aba por equipe, um código por dia (`0`, `1`, `2`, `A`, `AM`, `F`, `LTS` e outros), com cores e índices (D.A, A.A, ALE, GAP, INS) atualizados enquanto se digita.
- **Direito à folga mensal**: a cada 14 serviços de 12h nasce uma folga, válida a partir do dia seguinte; saldos acumulam entre meses.
- **Fluxo de fechamento**: Aberto → Conferido → Fechado, com devolução e reabertura justificadas, travamento do mês e recálculo em cascata dos meses seguintes.
- **Planilhas oficiais** em XLSX e CSV (frequência e direito à folga), com legenda, assinaturas e proteção contra injeção de fórmulas.
- **Importação de funcionários e saldos** por CSV, com prévia, validação e gravação "tudo ou nada".
- **Códigos de lançamento configuráveis** pelo administrador, com efeito definido em dados (soma, pausa, zera, nenhum).
- **Perfis de acesso**: Elaborador, Conferente, Comandante e Administrador, cada um com permissões mínimas.
- **Auditoria**: registro de logins, falhas, downloads, importações e todas as mudanças de estado do mês.
- **Backup criptografado** com verificação automática por restauração em banco temporário.

## Destaques técnicos

| Tema | O que foi feito |
| --- | --- |
| Regras de negócio | Motor puro em `regras.py`, dirigido por tabela de códigos, testado contra uma planilha de referência |
| Segurança | Login em todas as telas, 2FA TOTP, bloqueio após 5 erros (30 min), sessão de 30 min, senha mínima de 12 caracteres com Argon2, cabeçalhos HTTPS/HSTS, proteção CSRF e de fórmulas em planilhas |
| Integridade | Trava no modelo impede alterar lançamentos de mês fechado; histórico imutável de eventos |
| Testes | 258 testes automatizados (regras, telas, permissões, planilhas, importação, backup), executados no GitHub Actions |
| Operação | PostgreSQL, Waitress, Caddy com HTTPS, serviços do Windows (NSSM), tarefas agendadas de backup e de teste de restauração |
| Qualidade | Lint com ruff, verificação de migrações e `manage.py check` na integração contínua |

## Arquitetura

```mermaid
flowchart LR
    N[Navegador] -->|HTTPS 443| C[Caddy]
    C -->|127.0.0.1:8000| W[Waitress]
    W --> D[Django]
    D --> P[(PostgreSQL)]
    D --> R[regras.py<br/>motor puro]
    D --> X[planilhas.py<br/>XLSX / CSV]
```

Mais detalhes em [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md).

## Tecnologias

Python 3.12+, Django 6.1, django-axes, django-otp e django-two-factor-auth, django-simple-history, Argon2, openpyxl, PostgreSQL 16 (produção) ou SQLite (desenvolvimento), Waitress, Caddy, pytest e ruff.

## Como rodar no seu computador

Pré-requisitos: Python 3.12 ou mais novo e Git.

```bash
git clone https://github.com/Robson-Rosa/controle-frequencia.git
cd controle-frequencia

python -m venv .venv
# Windows (PowerShell):  .\.venv\Scripts\Activate.ps1
# Linux e macOS:         source .venv/bin/activate

pip install -r requirements.txt
```

Crie um arquivo `.env` na raiz com este conteúdo (apenas para desenvolvimento):

```ini
SECRET_KEY=troque-por-uma-chave-longa-e-aleatoria
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
```

Prepare o banco e os dados iniciais:

```bash
python manage.py migrate
python manage.py loaddata equipes codigos
python manage.py criar_perfis
python manage.py createsuperuser
python manage.py importar_funcionarios dados_teste/funcionarios_teste.csv
python manage.py runserver
```

Abra <http://127.0.0.1:8000/>, entre com o superusuário e, em `/admin/`, associe seu usuário a um perfil (grupo), por exemplo Elaborador. Perfis com 2FA obrigatório pedem a configuração do aplicativo autenticador no primeiro acesso (Google Authenticator, Microsoft Authenticator ou similar). Os funcionários de `dados_teste/` são **fictícios**.

## Testes e qualidade

```bash
pytest          # 258 testes
ruff check .    # lint
python manage.py check
```

## Instalação em servidor

O passo a passo completo (PostgreSQL, Caddy com HTTPS, serviços do Windows e backups) está em [`GUIA_SERVIDOR.md`](GUIA_SERVIDOR.md). O modelo de configuração é o [`.env.exemplo`](.env.exemplo).

## Estrutura do repositório

```text
config/            configuração do Django (settings, urls)
frequencia/        aplicação principal
  regras.py        motor de regras (puro, sem banco)
  servicos.py      apuração mensal usando o banco
  fechamento.py    fluxo conferir, fechar, reabrir
  planilhas.py     geração de XLSX e CSV
  importacao.py    importação por CSV
  auditoria.py     registro de eventos de segurança
  management/      comandos: backup, restauração, importação
  tests/           testes automatizados
servidor/          Waitress, Caddyfile e instalador de serviços (Windows)
templates/         telas de login e base do sistema
docs/              arquitetura, regras de negócio e decisões técnicas
dados_teste/       funcionários fictícios para desenvolvimento
```

## Documentação

- [Arquitetura](docs/ARQUITETURA.md)
- [Regras de negócio](docs/REGRAS_DE_NEGOCIO.md)
- [Decisões técnicas](docs/DECISOES_TECNICAS.md)
- [Política de segurança](SECURITY.md)
- [Como contribuir](CONTRIBUTING.md)
- [Histórico de versões](CHANGELOG.md)

## Aviso sobre dados

Este repositório contém **somente dados fictícios**. Nomes, R.E, unidades e códigos usados em testes e capturas de tela foram inventados. Nunca envie dados reais de pessoas, senhas ou chaves para o repositório.

## Licença

Distribuído sob a licença MIT. Veja [`LICENSE`](LICENSE).

## Autor

**Robson Rosa** · [LinkedIn](https://www.linkedin.com/in/robson-da-silva-rosa-363a92257) · [GitHub](https://github.com/Robson-Rosa)
