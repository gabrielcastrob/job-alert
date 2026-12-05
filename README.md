# Job Alert

Busca ofertas cada 2 horas con GitHub Actions, filtra según `config.yaml`, te avisa por Telegram y/o correo solo de las ofertas **nuevas**, y publica una página en GitHub Pages para revisarlas desde el celular o el computador.

## Puesta en marcha (≈15 min)

### 1. Subir a GitHub
Crea un repositorio nuevo (puede ser privado) y sube todo el contenido de esta carpeta, incluida `.github/`.

### 2. Credenciales de Adzuna (gratis)
Regístrate en https://developer.adzuna.com/ y copia tu `app_id` y `app_key`.

### 3. Telegram (alertas al celular y al PC)
1. En Telegram abre **@BotFather** → `/newbot` → guarda el **token**.
2. Escríbele cualquier mensaje a tu bot nuevo.
3. Abre `https://api.telegram.org/bot<TOKEN>/getUpdates` y copia el número de `"chat":{"id":...}`.

### 4. Correo (opcional)
Con Gmail: activa la verificación en 2 pasos y crea una **contraseña de aplicación** (https://myaccount.google.com/apppasswords). Úsala como `SMTP_PASSWORD`.

### 5. Secrets
En el repo: **Settings → Secrets and variables → Actions → New repository secret**. Crea los que uses:

| Secret | Para qué |
|---|---|
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Fuente Adzuna |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Alertas Telegram |
| `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_TO` | Alertas por correo |

### 6. Activar la página
**Settings → Pages → Deploy from a branch → `main` / carpeta `/docs`**. Tu link será `https://<usuario>.github.io/<repo>/`. En el celular ábrelo y usa "Agregar a pantalla de inicio".

### 7. Primera ejecución
Pestaña **Actions → Buscar ofertas → Run workflow**. La primera vez te llegarán todas las ofertas actuales que hagan match; después solo las nuevas.

## Personalizar
Edita `config.yaml` (palabras clave, exclusiones, ciudades, países, feeds RSS). No hay que tocar el código.

## Notas
- GitHub pausa los workflows programados si el repo pasa 60 días sin actividad; aquí el bot hace commits, así que se mantiene activo mientras haya ofertas nuevas.
- Para probar en local: `pip install -r requirements.txt` y `python main.py` (con las variables de entorno definidas).
- Solo usa APIs/feeds públicos; no hace scraping de LinkedIn.
