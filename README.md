# Estrategia BTC por zonas — vigilante automático

App que revisa la estrategia todos los días y te avisa por **Telegram** y **mail** qué hacer, por qué y qué condiciones se cumplen.
Corre gratis en **GitHub Actions**: no necesitás dejar ninguna compu prendida.

## Qué hace

| Cuándo | Qué revisa | Qué te manda |
|---|---|---|
| Día 5 de cada mes | Aporte mensual | Comprar USD 1.000 de BTC (o guardarlos en USDC durante la pausa de techo) · recompra escalonada de los USDC si MVRV < umbral (1/6 cerca del umbral, 1/3 con 10% abajo, 1/2 con 20% abajo) · red de seguridad 1/6 desde el mes 33 · pago de adelantos |
| Cada lunes (o el primer día de la semana en que corra, si GitHub salteó el lunes) | Zona de techo | Vender de forma creciente: 1% la primera semana, +1% por cada venta del ciclo, hasta 6% (si se cumplen las 4 condiciones) · aviso "zona de euforia, todavía no vender" · resumen semanal |
| Todos los días | Préstamo Nexo | LTV estimado, regla de salida si BTC cae −15%, aviso de los 45 días · en el panel: cuándo cancelar, comprar o pagar, y cuánto ampliar |
| Opcional | Adelantos en correcciones alcistas | Desactivado por defecto (`opcion_adelantos.activa`) |

Cada mensaje trae: la acción, el monto en USD y BTC, el motivo, cada condición con ✅/❌, la fase del ciclo, los umbrales extrapolados del ciclo actual y tu cartera.

## Pausa de techo

Desde la **primera venta del ciclo** (señal de que estamos en la zona cara), el aporte mensual se **guarda en USDC** en vez de comprar BTC. La pausa termina cuando el MVRV baja del umbral de recompra —ahí se recompra todo junto, lo vendido y lo guardado— o, si eso no pasa, en el mes 33 del ciclo (red de seguridad). Si en un ciclo nunca se vende, no hay pausa.

En el historial 2016–2026 dejó entre +7% y +18% más BTC por ciclo que comprar todos los meses. Se apaga con `pausa_aporte.activa: false`.

## Riesgos conocidos (pruebas de estrés)

Se probaron 10 escenarios diseñados para romper las reglas (superciclo sin bear, bear corto, techo tardío/temprano, piso tardío, doble techo, lateral alto, blow-off, invierno cripto) con 11 caminos de volatilidad cada uno, desde hoy hasta 2034:

- La estrategia le gana al DCA en 9 de 10 escenarios (mediana +14% a +68% en BTC).
- **Superciclo** (suba sin bear después del techo): pierde contra el DCA (mediana −9%, peor −30%). Es el riesgo estructural de vender en el techo; ningún ajuste lo elimina sin bajar mucho el promedio.
- La **red de seguridad** (mes 33) a veces recompra más caro de lo que vendió (11 de 110 caminos). Es el costo del seguro contra el superciclo: con `recompra.red_con_tope: true` no pasa nunca y el promedio mejora +0,8 pp, pero en el superciclo la pérdida sube a −15%.
- **Detectar el superciclo a tiempo** (dic-2026, con venta creciente y tope): ninguna regla automática con precio y MVRV ayudó.
  - Recompra de protección apenas termina la ventana (precio > 1,5× tu venta): superciclo −16% → −20%, ciclo largo −0,5% → −14%.
  - Volver a vender poco si el precio supera tu venta más alta (×1,1 / ×1,2): superciclo −16% sin cambio, historia −2 pp.
  - Núcleo 60% / 65%: superciclo −14% / −13%, pero historia 2016–26 +58% → +52% / +48%.
  - Conclusión: el daño del superciclo se hace al vender y no se distingue de un ciclo largo hasta que ya pasó. Se acota con el núcleo del 50% y se decide a mano con la alerta "Posible superciclo" y la sugerencia del tope.
- No modelado: comisiones y spread, impuestos sobre ventas con ganancia, riesgo de contraparte de los USDC.

## Health check de datos y canales

Cada corrida registra si respondieron **Coin Metrics** (y si sus datos están al día), **CoinGecko**, **BGeometrics**, **Telegram**, el **mail** (envío y lectura). Si una fuente falla más que su tolerancia (3 h Coin Metrics y canales, 12 h CoinGecko e IMAP, 72 h BGeometrics y datos viejos) te llega **un** aviso "⚠️ Health check" —por el otro canal si el que falla es Telegram o el mail— y otro "✅" cuando se recupera. El panel muestra el estado en "Estado de los datos".

Si el workflow entero falla, el último paso te avisa por Telegram con el link a la corrida.

**Opcional, recomendado — aviso si la app deja de correr** (por ejemplo, si GitHub pausa el cron): creá un check gratis en https://healthchecks.io con período de 1 hora y gracia de 3 horas, y cargá su URL de ping como secret `HEALTHCHECK_URL`. Si deja de recibir pings, healthchecks.io te manda un mail.

## Alertas de revisión del modelo

No cambian reglas: avisan una vez por situación y ciclo cuando un supuesto puede estar fallando, con un texto listo para pegar en Claude:

- **Posible superciclo**: pasada la ventana, 4 semanas con el precio 30% arriba de tu precio de venta.
- **Ciclo débil**: terminó la ventana sin llegar al umbral de venta.
- **El piso no llega**: mes 40 del ciclo sin que el MVRV baje del umbral de recompra.
- **Euforia fuera de escala**: MVRV 50% arriba del umbral de venta.
- **Nuevo ciclo**: cambió la época de halving (revisar fechas y umbrales).
- **Salto raro en los datos**: posible error del proveedor.

**Recordatorio:** cada alerta queda pendiente y te la vuelvo a mandar cada 3 días (`recordar_cada_dias`), siempre con el texto completo para pegar en la IA, hasta que la marques como revisada con el botón *✅ Ya lo revisé* de Telegram, el botón del mail (manda `[BTC] REVISADO <clave>`) o `/revisado <clave>`. `/pendientes` las lista y el panel las muestra como *⏳ sin revisar*.

Se ajustan en `revision_modelo` de `config.yml`.

## Tope de la red de seguridad (desde Telegram o el mail)

La red de seguridad (desde el mes 33) recompra aunque el piso no llegue. En un ciclo que se atrasa eso puede ser **más caro de lo que vendiste**. El tope evita eso: la red solo recompra por debajo de tu precio de venta, salvo que el precio lo supere en 50% (ahí recompra para no quedar afuera).

Desde el mes 30, si la red estaría por recomprar más caro que tu precio de venta y el tope está apagado, la app te lo sugiere con los números del momento y botones **✅ Activar tope / ✖️ Dejar como está** (Telegram y mail). Te lo recuerda cada semana mientras siga conviniendo y no respondas. También: `/tope si`, `/tope no`, `/tope` (ver cómo está). El cambio se guarda en la app, no en `config.yml`.

Pruebas de estrés con venta creciente: p10 −7,3% → −3,2%, ciclo largo −8,7% → −0,5%; a cambio, en un superciclo −10,7% → −16,0%.

## Calendario de ventas y reloj del ciclo (dic-2026)

**Calendario de ventas (activo):** entre los días 450 y 700 después del halving, las ventas que el MVRV ya autoriza se hacen al doble (tope 12% semanal). Sale de la idea "comprar 500 días antes del halving y vender 500 días después": los techos de 2017, 2021 y 2025 cayeron 525–546 días después del halving y los pisos 513–542 días antes del siguiente. Estrés: historia 2016–26 +60% → +83%, historia remezclada con ciclo +141% → +183%, sin ciclo −6% → −7%, simulaciones +41% → +44%; empeora si el ciclo se estira (ciclo largo −8% → −12%, bear de 3 años +13% → +6%; p10 −6,1% → −8,2%). Comparada sola, la regla 500/500 rinde mucho más con ciclo (+668% remezclada) pero pierde fuerte si el ciclo se corre (ciclo largo −46%).

**Reloj del ciclo** (panel → Mercado hoy → "¿El ciclo viene en fecha?"): muestra cuándo cayó el techo del ciclo y el piso contra las fechas históricas (✅ en fecha, ⚠️ fuera, ⏳ provisorio) y el estado del calendario. Si un techo o piso queda confirmado fuera de fecha, llega la alerta **"El ciclo se salió de fecha"** con botón para apagar el calendario. Comandos: `/calendario no`, `/calendario si`, `/calendario` (o mail `[BTC] CALENDARIO NO|SI`).

- `solo_en_fecha: true` lo hace automático (el calendario solo pesa si el piso previo cayó en fecha ±45 días): corrige el ciclo largo (−12% → −8%) y el bear largo (+6% → +13%) pero resigna cerca de la mitad de la mejora (con ciclo +141% → +133%; promedio de simulaciones +43,9% → +41,8%). Queda apagado: preferimos el aviso y la decisión a mano.
- Se probó estimar el desfase comparando la forma del precio con ciclos anteriores: con dos ciclos de historia el resultado saltaba de un extremo al otro (en el techo de 2021, que cayó en fecha, decía "180 días adelantado"). No es confiable y no se usa.

## Robustez (dic-2026)

`python -m estres.robustez` (o el workflow manual **Robustez de la estrategia**) corre cuatro pruebas más duras que la suite de estrés. Resultados completos en `estres/robustez.md`.

- **Fuera de muestra:** eligiendo la regla solo con 2016–2020, la venta creciente + recompra escalonada queda 3.ª de 18 en 2020–2026 (que no vio); eligiendo con 2016–2024, queda 2.ª de 18 en 2024–2026. La venta "temporal" y "por euforia" se veían bien al elegir y quedan 14.ª y 17.ª: esas sí eran casualidad.
- **Sensibilidad:** la mayoría de los parámetros son planos (umbrales, días de euforia, fin de la ventana, tope 5–8%). La historia real es muy ruidosa: correr la ventana un mes, pedir 70% en vez de 75% del máximo o decidir con datos de 1–3 días antes mueve el resultado 2016–26 entre −10 y +60 puntos, casi siempre por decisiones de 2016–2020. **Diferencias de menos de ~10 puntos en la historia no son señal**; las simulaciones (256 caminos) son la referencia para comparar reglas.
- **Historia real remezclada** (bloques reales de precio y precio realizado, sin modelo propio de MVRV):
  - Con ciclo de 4 años: la estrategia gana siempre (media +153% vs DCA, peor caso +42%; con ciclos a la mitad, +132%).
  - **Sin ciclo de 4 años: pierde contra el DCA** (mediana −13%, 35 de 60 caminos pierden; con poca volatilidad, 51 de 60). Toda la ventaja depende de que el ciclo siga existiendo. Las alertas "Ciclo más débil", "El piso no llega" y "Posible superciclo" son las que avisan si se rompe.
- **Ejecución imperfecta** (con confirmación como en la app): confirmar 2 a 5 días tarde cambia poco (±2 pp en escenarios). **Saltearse operaciones es lo que más cuesta:** 20% salteadas = −10 pp en la historia y −3 pp en escenarios; 50% = −40 pp y −18 pp.
- **Candidato sin activar:** red de seguridad en el mes 36 en vez del 33: simulaciones +41,2% → +43,3%, p10 −6,1% → −1,7%, ciclo largo −7,6% → +0,6%; a cambio, peor caso −32% → −37% (superciclo −11% → −12%) e historia −1 pp. Pero en la historia remezclada no cambia nada (con ciclo: +153% vs +152%; sin ciclo: igual dentro del ruido): la mejora sale de escenarios diseñados por nosotros (ciclo largo, techo tardío). **No se activa.**

## Simulaciones de estrés

**Cambios de reglas aceptados (dic-2026): venta creciente con tope 6% y recompra escalonada.** Recompra escalonada sobre la venta creciente: promedio +38,9% → +41,2%, p10 −7,3% → −6,1%, historia 2016–26 +58,7% → +60,2%. Venta creciente: Contra el 3% fijo: historia 2016–26 +58,7% (antes +49,5%), promedio de simulaciones +38,9% (antes +33,4%), a cambio de una cola peor: p10 −7,3% (antes −3,2%). `estres/base.json` se regeneró con la regla nueva; el PR que la introduce marca el p10 contra la base de main, y es esperado.

`python -m estres` corre la app real sobre **256 caminos** (16 escenarios diseñados para romper las reglas × 11 caminos de volatilidad + 80 ciclos Monte Carlo) de dic-2026 a dic-2034, más la historia real 2016–2026, y compara contra el DCA. El workflow **Simulaciones de estrés** lo corre en cada PR que toca `estrategia/`, `config.yml` o `estres/`, compara contra `estres/base.json` de `main` y **falla** si empeora la media (>1 pp), el percentil 10 (>2 pp), el peor caso (>5 pp), la mediana de algún escenario (>5 pp) o la historia (>1%). El informe queda en el resumen de la corrida. Si el cambio es intencional, actualizá la base con `python -m estres --actualizar-base`.

## Confirmador: Reserve Risk

Junto a cada compra y recompra, la app muestra el **Reserve Risk** (BGeometrics, plan gratis, una consulta por día). En todos los pisos históricos quedó entre 0,0004 y 0,0007: si está debajo de `confirmadores.reserve_risk.umbral_piso` (0,0007) la compra queda **confirmada** ✅; si no, se marca ⚪. **No dispara ni frena nada**: la regla de MVRV manda. Se desactiva con `confirmadores.reserve_risk.activo: false`.

## Panel: resumen, gráficos y simulador

En cada revisión la app arma `panel.html`, una página que se abre en el navegador (también en el celular) con dos pestañas:

- **Resumen**: cuántos BTC tenés, valor total, cuánto pusiste y resultado, comparación contra haber hecho solo DCA, situación del mercado (precio, MVRV, fase, distancia a los umbrales, las 4 condiciones de venta), gráficos de precio con tus operaciones, MVRV con los umbrales y tus BTC en el tiempo, pendientes y la tabla de pasos ejecutados.
- **Simulador**: el mismo simulador de siempre, arrancando con los datos de mercado actualizados y con tus BTC reales.

Te llega adjunto al resumen de cada lunes (mail y Telegram) y cuando quieras con `/panel`. También queda guardado en la rama `datos` del repo.

**Con link fijo y privado (Cloudflare Pages + Access):** si cargás los secrets `CLOUDFLARE_API_TOKEN` (permiso *Account › Cloudflare Pages › Edit*) y `CLOUDFLARE_ACCOUNT_ID`, cada corrida publica el panel en `https://panel.btc-strat.pages.dev`. En Cloudflare: *Workers & Pages › btc-strat › Settings › Access policy › Enable* para que pida tu mail y un código.

> Para abrirlo desde el celular: en Telegram tocá el archivo y elegí abrirlo con el navegador; en Gmail, descargalo y abrilo. El simulador necesita internet (carga la librería de gráficos).

## Panel: pestaña Préstamo

Todo se calcula contando **solo el BTC como garantía** (el caso conservador).

- **Tu préstamo hoy**: deuda con el interés acumulado, LTV, días, cuánto puede caer BTC hasta el primer aviso de Nexo (71,4%), suba desde tu precio de entrada y zona del ciclo (piso, neutral o techo según el MVRV).
- **¿Qué hacer hoy?**
  - *Cancelar*: si usaste parte del préstamo para comprar BTC (`prestamo.apalancado_usd`), te dice en qué celda de la matriz estás y qué toca.
  - *Plata extra (aporte, sueldo)*: **comprar BTC** solo en zona de piso con LTV < 55%; **pagar** en zona de techo, en neutral o con LTV ≥ 60% (pagar rinde la tasa anual seguro).
  - *Ampliar la deuda*: solo si se cumplen a la vez zona de piso, LTV final ≤ 40%, reserva para otra caída de 40% y plata que no necesitás en 12–18 meses. Te dice hasta cuánto.
- **Matriz: cuándo cancelar**: suba de BTC (−30% a +100%) × días de préstamo (30 a 365), con tres vistas: qué hacer, ganancia en USD contra no haber pedido y LTV. Las reglas, en orden: ⚠️ *Bajar deuda* si el LTV ≥ 65% · ✅ *Cancelar* si la ganancia ≥ USD 200 · ⏱ *Cerrar por tiempo* desde los 180 días · *Mantener* / *Esperar*. Los supuestos se cambian en la página y la matriz se recalcula; ↺ vuelve a los de `config.yml`. El recuadro marca dónde estás hoy.
- **Calculadora: cuánto ampliar**: con garantía, deuda y LTV objetivo, cuánto pedir para comprar BTC y quedar justo en ese LTV: `X = (LTV·Garantía − Deuda) ÷ (1 − LTV·(1 − spread))`.

Los parámetros están en `prestamo.matriz` y `prestamo.decision` de `config.yml`. Las fórmulas están en `estrategia/deuda.py` (y repetidas en JavaScript en `estrategia/panel_prestamo.py`); `tests/test_deuda.py` verifica que den los mismos números que la planilla.

## Confirmar lo que hiciste

Cada acción (compra, venta, recompra, adelanto, pago) queda **pendiente** hasta que la marques. Tu cartera solo se actualiza con lo confirmado.

- **En el mail**: botones *✅ Lo hice*, *✏️ Otro monto* y *✖️ No lo hice*. Cada uno abre un mail ya escrito hacia el buzón de la app: solo tocás **Enviar**. En *Otro monto* cambiás los números `usd=` y `btc=` antes de enviar.
- **En Telegram**: botones *✅ Hice…* / *✖️ No* debajo del mensaje, o `/hecho ID`, `/hecho ID 1450 0.018`, `/no ID`.
- **Si no confirmás**: te lo vuelve a mandar cada día (🔔 Recordatorio) con el monto al precio del día. Vence a los 6 días las ventas (el lunes siguiente hay recomendación nueva) y a los 25 las compras; al vencer te avisa.
- La app revisa tus confirmaciones **cada hora**; los avisos salen desde las 9 (Mendoza).

Para volver al modo anterior (asumir que todo se hizo) poné `confirmacion.activa: false`.

Los umbrales se recalculan solos: cuando se cierra una época de halving, la app agrega el techo y el piso de MVRV de esa época y vuelve a extrapolar.

## Puesta en marcha (unos 15 minutos)

### 1. Repositorio
1. Creá un repositorio **privado** en GitHub (ej. `estrategia-btc`).
2. Subí todos los archivos de esta carpeta (botón *Add file → Upload files*, arrastrando la carpeta completa, incluida `.github`).

> Si la carpeta `.github` no se sube arrastrando, creá a mano el archivo `.github/workflows/revision.yml` y pegá su contenido.

### 2. Bot de Telegram
1. En Telegram hablale a **@BotFather** → `/newbot` → elegí nombre. Te da un **token** (`123456:ABC...`).
2. Escribile cualquier cosa a tu bot nuevo.
3. Abrí en el navegador `https://api.telegram.org/bot<TOKEN>/getUpdates` y buscá `"chat":{"id":NNNNNN` → ese número es tu **chat_id**.

### 3. Mail (Gmail)
1. Activá la verificación en dos pasos en tu cuenta de Google.
2. Entrá a *Cuenta de Google → Seguridad → Contraseñas de aplicaciones* y creá una (16 letras).
3. La misma contraseña sirve para leer tus confirmaciones (IMAP, `imap.gmail.com`). Gmail lo trae activado; si no, *Configuración → Reenvío y correo POP/IMAP → Habilitar IMAP*.

Podés usar tu Gmail de siempre para todo, o crear uno solo para la app (más prolijo). La app solo acepta confirmaciones enviadas desde `SMTP_USER` o `EMAIL_TO`.

### 4. Secrets
En el repo: *Settings → Secrets and variables → Actions → New repository secret*. Cargá:

| Secret | Valor |
|---|---|
| `TELEGRAM_BOT_TOKEN` | token de BotFather |
| `TELEGRAM_CHAT_ID` | tu chat_id |
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `465` |
| `SMTP_USER` | tu Gmail |
| `SMTP_PASS` | la contraseña de aplicación |
| `EMAIL_TO` | mail donde querés recibir los avisos |
| `HEALTHCHECK_URL` | (opcional) URL de ping de healthchecks.io |

Si no cargás los de mail, solo usa Telegram (y viceversa). **Nunca** pongas estas claves en los archivos del repo.

### 5. Tu tenencia inicial
Editá `estado.json` con lo que tenés hoy:

```json
"btc": 0.0257,
"usdc": 0,
"btc_maximo": 0.0257
```

O, ya andando, mandale al bot: `/ajustar btc 0.0257` y `/ajustar maximo 0.0257`.

### 6. Probar
*Actions → Revisión diaria de la estrategia BTC → Run workflow*, con `forzar = semanal` o `mensual`. En un minuto te llega el mensaje.

## Comandos del bot

Se leen en la próxima revisión (cada hora, no es instantáneo).

| Comando | Para qué |
|---|---|
| `/estado` | Resumen de cartera, umbrales y fase |
| `/panel` | Te manda el panel (resumen, gráficos y simulador) |
| `/pendientes` | Lo que falta confirmar, con su id |
| `/hecho V250310` | Confirmar tal cual se recomendó |
| `/hecho V250310 1450 0.018` | Confirmar con otro monto (USD, BTC) |
| `/calendario si` · `/calendario no` · `/calendario` | prender, apagar o ver el calendario de ventas |
| `/tope si` · `/tope no` · `/tope` | prender, apagar o ver el tope de la red de seguridad |
| `/revisado superciclo-2024` | marcar una alerta del modelo como revisada (deja de recordarla) |
| `/no V250310` | No lo hiciste: deja de recordarlo |
| `/compra 0.01 1000` | Registrar una compra (BTC, USD) |
| `/venta 0.002 200` | Registrar una venta |
| `/recompra 0.005 500` | Registrar una recompra con USDC |
| `/ajustar btc 0.05` | Corregir saldo (`btc`, `usdc`, `maximo`, `deuda`) |
| `/prestamo saldado` | Cortar las alertas del préstamo |
| `/ayuda` | Lista de comandos |

`/compra`, `/venta`, `/recompra` y `/ajustar` sirven para operaciones fuera de la estrategia o para corregir saldos.

## Configuración (`config.yml`)

- `aporte_mensual_usd`, `dia_de_aporte`: cuánto y cuándo.
- `ventas` / `recompra`: parámetros de la estrategia (venta creciente 1%→6% semanal, núcleo 50%, ventana 10–24 meses, piso 1,5…).
- `prestamo`: datos del préstamo de Nexo. **Cuando lo devuelvas, poné `activo: false`** (o mandá `/prestamo saldado`). `precio_entrada` y `apalancado_usd` (lo que pediste para comprar BTC; sumalo también a `colateral_btc`) alimentan la matriz; `matriz` y `decision` son los umbrales de la pestaña Préstamo.
- `opcion_adelantos.activa`: `true` para recibir avisos de compra adelantada en correcciones de mercado alcista.
- `notificaciones`: prender/apagar Telegram, mail y resumen semanal.
- `confirmacion`: activar la confirmación y cada cuántos días recordar. `hora_de_aviso`: desde qué hora salen los avisos.

## Archivos

- `estrategia/reglas.py` — las reglas (umbrales, condiciones, acciones).
- `estrategia/mensajes.py` — arma los mensajes.
- `estrategia/datos.py` — precio y MVRV (Coin Metrics, CoinGecko de respaldo para el precio).
- `estado.json` — tu cartera según la app. La app lo guarda en la rama **`datos`** (no en `main`), junto con `registro.csv` y `panel.html`, para que `main` pueda quedar protegida.
- `registro.csv` — historial de todas las recomendaciones.
- `estrategia/pendientes.py` — confirmaciones, recordatorios y vencimientos.
- `estrategia/panel.py` y `simulador.tpl.html` — el panel.
- `estrategia/deuda.py` y `estrategia/panel_prestamo.py` — decisiones del préstamo y su pestaña del panel.
- `panel.html` — el último panel generado.
- `estrategia/salud.py` y `estrategia/revision.py` — health check y alertas de revisión del modelo.
- `estres/` — simulaciones de estrés (`base.json` es la referencia).
- `tests/` — 32 tests (23 unitarias, 9 de integración), incluida una reproducción histórica 2019–2026 que da los mismos BTC que el backtest.

### Pruebas

- **Unitarias** (17): umbrales, reglas de compra/venta/recompra, pausa, préstamo, comandos, mensajes y confirmaciones.
- **Integración** (9): reproducción del backtest 2019–2026 día por día, pausa de techo en un ciclo completo, recordatorios y vencimientos, lectura de confirmaciones por mail (IMAP simulado), panel completo y la app de punta a punta por línea de comandos.

Usan `tests/config_prueba.yml` y un estado fijo, así que no dependen de tu `config.yml` ni de tu `estado.json`. El workflow **Tests** las corre en cada commit de un PR hacia `main` (primero unitarias, después integración).

Correr local: `pip install -r requirements.txt && python -m pytest -q` (solo unitarias: `-m "not integracion"`)
Simular un día: `python -m estrategia.main --csv tests/btc_2015_2026.csv --fecha 2025-03-10 --forzar semanal --no-enviar`

## Límites

- El MVRV viene de la API comunitaria de Coin Metrics, que publica con un día de atraso. Las condiciones usan el dato de ayer; el monto usa el precio actual.
- Correr cada hora usa unos 750 de los 2.000 minutos gratis por mes de GitHub para repos privados. Si querés ahorrar, cambiá el cron a cada 3 horas (`17 */3 * * *`): las confirmaciones tardan más en registrarse.
- GitHub puede demorar el cron unos minutos en horas pico, y pausa los workflows programados de repos sin actividad por 60 días (los commits del estado lo mantienen activo).
- La app **no opera** por vos: avisa. La decisión y la ejecución son tuyas. No es asesoramiento financiero.
