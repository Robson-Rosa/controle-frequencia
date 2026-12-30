# Política de segurança

## Versões com suporte

Apenas a versão mais recente da branch `main` recebe correções de segurança.

## Como relatar uma vulnerabilidade

Não abra uma issue pública. Use o recurso **Report a vulnerability** da aba *Security* deste repositório (relato privado) ou escreva para o e-mail do autor, informado no perfil do GitHub.

Inclua, se possível: descrição do problema, passos para reproduzir e o impacto esperado. Você receberá uma resposta em até 7 dias.

## O que o projeto já faz

- Login obrigatório em todas as telas e 2FA TOTP para perfis privilegiados.
- Bloqueio após 5 tentativas erradas e sessão que expira em 30 minutos.
- Senhas com Argon2 e mínimo de 12 caracteres.
- Permissões por perfil, trava de mês fechado e registro de auditoria.
- HTTPS e cookies seguros em produção; o sistema recusa iniciar em produção com `DEBUG` ligado, chave fraca ou `ALLOWED_HOSTS` vazio.
- Planilhas protegidas contra injeção de fórmulas.
- Backups criptografados.

## Regras para quem contribui

- Nunca envie senhas, chaves (`SECRET_KEY`, `BACKUP_CHAVE`), arquivos `.env`, bancos de dados ou backups.
- Use apenas dados fictícios em testes, exemplos e capturas de tela.
