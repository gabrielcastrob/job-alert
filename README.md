# Job Alert Chile

Busca ofertas cada 2 horas con GitHub Actions, filtra según `config.yaml`, te avisa por Telegram y/o correo solo de las ofertas **nuevas**, y publica una página en GitHub Pages para revisarlas desde el celular o el computador.

## Fuentes

| Fuente | Cómo funciona |
|---|---|
| **LinkedIn, Computrabajo, Indeed, Laborum, Trabajando** | Creas alertas de empleo en cada portal; el script lee esos correos por IMAP (solo lectura) y extrae las ofertas. No se hace scraping: los términos de LinkedIn lo prohíben. |
| **Jooble** | API oficial gratuita, agrega miles de portales; se consulta con tus palabras clave en Chile. |
| **Empleos Públicos** (y otras páginas de convocatorias) | Lector genérico de enlaces de páginas públicas. No hay API ni RSS oficial, y el sitio puede cargar con JavaScript: revisa el log de la primera ejecución para confirmar que encuentra enlaces. |
| **RSS** | Cualquier feed que pegues en `config.yaml`. |

## Puesta en marcha

### 1. Alertas en los portales (lo más importante para LinkedIn)
En LinkedIn → Empleos → busca (ej. "SIG", "teledetección", ubicación Chile) → activa **"Alerta de empleo"** con frecuencia diaria y entrega por correo. Haz lo mismo en Computrabajo, Indeed, Laborum y Trabajando con el mismo correo (Gmail).

### 2. Contraseña de aplicación de Gmail
Activa la verificación en 2 pasos y crea una **contraseña de aplicación**: https://myaccount.google.com/apppasswords. En Gmail, verifica que IMAP esté habilitado (Configuración → Reenvío y correo POP/IMAP).

### 3. Jooble
Pide tu API key gratis en https://jooble.org/api/about (te la envían por correo).

### 4. Telegram (alertas al celular y al PC)
1. En Telegram abre **@BotFather** → `/newbot` → guarda el **token**.
2. Escríbele cualquier mensaje a tu bot nuevo.
3. Abre `https://api.telegram.org/bot<TOKEN>/getUpdates` y copia el número de `"chat":{"id":...}`.

### 5. Secrets
En el repo: **Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Para qué |
|---|---|
| `JOOBLE_API_KEY` | Fuente Jooble |
| `IMAP_USER`, `IMAP_PASSWORD` | Leer las alertas de los portales (tu Gmail + contraseña de aplicación) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Alertas por Telegram |
| `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_TO` | (Opcional) Resumen de ofertas nuevas por correo |

### 6. Primera ejecución y página
**Actions → Buscar ofertas → Run workflow.** Esto crea la carpeta `docs/`. Luego activa **Settings → Pages → Deploy from a branch → `main` / `/docs`**. Tu link: `https://<usuario>.github.io/<repo>/`; en el celular usa "Agregar a pantalla de inicio".

La primera vez te llegarán todas las ofertas actuales que hagan match; después solo las nuevas.

## Personalizar
Edita `config.yaml`: palabras clave (`queries`, `include`), exclusiones, ubicaciones de Jooble, remitentes de alertas y páginas web a vigilar. No hay que tocar el código.

## Notas
- Si una fuente falla, las demás siguen funcionando; el error queda en el log de la ejecución.
- El repo es público si lo dejaste así: `state.json` y la página incluyen las ofertas encontradas. Los secrets no se exponen.
- Prueba local: `pip install -r requirements.txt` y `python main.py` con las variables de entorno definidas.
