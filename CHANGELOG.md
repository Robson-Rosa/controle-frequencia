# Histórico de versões

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [1.0.0] - 2026-12-30

Primeira versão pública.

### Adicionado
- Lançamento de frequência em grade por equipe, com índices D.A, A.A, ALE, GAP e INS ao vivo.
- Motor de regras do direito à folga mensal, com saldos acumulados entre meses.
- Fluxo de fechamento (aberto, conferido, fechado) com devolução, reabertura e recálculo em cascata.
- Geração de planilhas XLSX e CSV de frequência e de direito à folga.
- Importação de funcionários e saldos por CSV, com prévia.
- Códigos de lançamento configuráveis.
- Perfis de acesso, 2FA TOTP, bloqueio por tentativas, sessão de 30 minutos e auditoria.
- Backup criptografado, verificação por restauração e restauração controlada.
- Guia de instalação em servidor Windows com PostgreSQL, Caddy e Waitress.
- Integração contínua com lint, verificações do Django e 258 testes.
