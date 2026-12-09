# Deploy do PetPals (Docker + HTTPS)

Guia rápido para aceder ao PetPals no PC e no telemóvel com os dados sincronizados e encriptados.

## 1. Gerar chaves de segurança

No terminal, gera uma chave de encriptação Fernet e uma secret key de sessão:

```bash
python -c "from cryptography.fernet import Fernet; print('PETPALS_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
python -c "import secrets; print('PETPALS_SECRET_KEY=' + secrets.token_urlsafe(48))"
```

Copia `.env.example` para `.env` e preenche esses dois valores (guarda uma cópia da `PETPALS_ENCRYPTION_KEY` num gestor de passwords — sem ela os textos cifrados não podem ser lidos).

## 2. Subir com Docker + Caddy (HTTPS)

- **Num VPS com domínio próprio**: define `PETPALS_DOMAIN=petpals.teudominio.com` no `.env` (ou variável de ambiente) para o Caddy emitir certificado Let's Encrypt automático.
- **Uso privado via Tailscale ou rede local**: deixa `PETPALS_DOMAIN=localhost` ou usa `tailscale serve` apontando para o servidor.

```bash
cd docker
docker compose up -d --build
```

Na primeira abertura no browser, a app pede para criares a tua **conta privada** (depois disso o registo público fica bloqueado) e os teus intervalos de **autocuidado**.

## 3. Gerir contas pela linha de comandos

```bash
python -m app.core.accounts create-user outro_utilizador
python -m app.core.accounts reset-password teu_utilizador
```
