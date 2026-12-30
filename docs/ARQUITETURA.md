# Arquitetura

## Visão geral

```mermaid
flowchart TB
    subgraph Servidor
        C[Caddy<br/>HTTPS 443] --> W[Waitress<br/>127.0.0.1:8000]
        W --> D[Django]
        D --> P[(PostgreSQL 16<br/>127.0.0.1:5432)]
        T[Tarefas agendadas] --> B[backup_banco<br/>verificar_backup]
        B --> P
    end
    N[Navegador na rede interna] --> C
    B --> A[(Pasta de backup<br/>outro disco ou rede)]
```

Só o Caddy aceita conexões da rede. O Waitress e o PostgreSQL escutam apenas em `127.0.0.1`.

## Camadas da aplicação

A regra é separar o que calcula do que armazena e do que mostra.

| Módulo | Responsabilidade | Depende de banco? |
| --- | --- | --- |
| `regras.py` | Motor de regras: índices e direito à folga a partir de uma lista de códigos | Não |
| `servicos.py` | Monta a entrada do motor a partir do banco e grava saldos | Sim |
| `fechamento.py` | Fluxo de estados do mês e suas permissões | Sim |
| `planilhas.py` | Gera XLSX e CSV a partir da apuração | Sim |
| `importacao.py` | Lê, valida e grava CSVs de funcionários e saldos | Sim |
| `auditoria.py` e `signals.py` | Registram eventos de segurança | Sim |
| `views.py` e `templates/` | Telas, permissões e respostas HTTP | Sim |

Como o motor é puro, os testes das regras rodam em milissegundos e não precisam de banco.

## Modelo de dados

```mermaid
erDiagram
    EQUIPE ||--o{ FUNCIONARIO : tem
    FUNCIONARIO ||--o{ LANCAMENTO : recebe
    CODIGOLANCAMENTO ||--o{ LANCAMENTO : classifica
    FUNCIONARIO ||--o{ SALDOFOLGA : acumula
    FECHAMENTOMES ||--o{ EVENTOFECHAMENTO : registra
    USUARIO ||--o{ REGISTROAUDITORIA : gera
```

- `Lancamento`: um código para um funcionário em um dia. Não pode ser alterado quando o mês não está aberto.
- `FechamentoMes`: estado do mês, cabeçalho e assinaturas.
- `SaldoFolga`: contador de serviços e folgas pendentes ao fim de cada mês fechado.
- `EventoFechamento` e `RegistroAuditoria`: registros que só se consultam.

## Fluxo do mês

```mermaid
stateDiagram-v2
    [*] --> Aberto
    Aberto --> Conferido: conferir (Conferente)
    Conferido --> Fechado: fechar (Comandante)
    Conferido --> Aberto: devolver (com motivo)
    Fechado --> Aberto: reabrir (Comandante, com motivo)
```

Ao fechar, o sistema grava o saldo de folga de cada funcionário. Ao reabrir e fechar de novo, os meses seguintes já fechados são recalculados.

## Segurança em camadas

1. **Rede**: acesso só pela rede interna, firewall limitado à sub-rede, porta 443.
2. **Transporte**: HTTPS no Caddy, HSTS e cookies seguros em produção.
3. **Autenticação**: senha com Argon2 (mínimo de 12 caracteres), 2FA TOTP para perfis privilegiados, bloqueio após 5 erros.
4. **Autorização**: permissões por perfil, com o mínimo necessário.
5. **Integridade**: trava de mês no modelo, histórico de alterações e eventos imutáveis.
6. **Dados em repouso**: backups criptografados com Fernet; chave guardada fora do servidor.
7. **Saídas**: proteção contra injeção de fórmulas nas planilhas e downloads sem cache.
