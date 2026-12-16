# Robustez de la estrategia (07/12/2026)

## Fuera de muestra: elegir con el pasado, medir en lo que no se vio

**Elegida con 2016–2020** → medida en 2020–2024 + 2024–2026:

| Puesto al elegir | Regla | Entrenamiento | Prueba | Puesto en la prueba |
|---|---|---|---|---|
| 1 | temporal + escalonada | +17.8% | +65.9% | 14 de 18 |
| 2 | creciente tope 8% + escalonada | +17.6% | +69.2% | 4 de 18 |
| 3 | creciente tope 6% + escalonada | +17.3% | +69.4% | 3 de 18 |
| 4 | por euforia + escalonada | +16.9% | +59.1% | 17 de 18 |
| 5 | creciente tope 4% + escalonada | +16.6% | +67.5% | 8 de 18 |
| 13 | 3% fijo + tercios | +14.4% | +66.8% | 10 de 18 |

**Elegida con 2016–2020 + 2020–2024** → medida en 2024–2026:

| Puesto al elegir | Regla | Entrenamiento | Prueba | Puesto en la prueba |
|---|---|---|---|---|
| 1 | creciente tope 8% + escalonada | +58.1% | +28.7% | 5 de 18 |
| 2 | creciente tope 6% + escalonada | +57.7% | +28.9% | 2 de 18 |
| 3 | temporal + escalonada | +57.1% | +26.6% | 11 de 18 |
| 4 | creciente tope 8% + tercios | +56.7% | +28.7% | 4 de 18 |
| 5 | creciente tope 6% + tercios | +56.4% | +28.9% | 1 de 18 |
| 10 | 3% fijo + tercios | +55.0% | +26.1% | 13 de 18 |


_fuera: 9 s_

## Ejecución imperfecta (con confirmación como en la app)

| Situación | Historia 2016–26 | Escenarios (media de 12 caminos) |
|---|---|---|
| Perfecta (todo el mismo día) | +60.2% (+0.0%) | +49.4% (+0.0%) |
| Confirmás 2 días después | +65.3% (+5.1%) | +48.5% (-0.9%) |
| Confirmás 5 días después | +61.6% (+1.4%) | +47.2% (-2.2%) |
| Salteás 20% de ventas/recompras | +49.9% (-10.4%) | +46.5% (-2.9%) |
| Salteás 50% de ventas/recompras | +19.9% (-40.3%) | +31.7% (-17.7%) |
| Datos con 3 días de atraso | +121.0% (+60.8%) | +49.6% (+0.2%) |
| Todo junto: 3 días tarde, 20% salteadas, datos 2 días viejos | +66.9% (+6.7%) | +40.8% (-8.6%) |

_ejecucion: 36 s_

## Historia real remezclada (bootstrap por bloques de 60 días)

Caminos armados con pedazos reales de precio y precio realizado (sin modelo propio de MVRV). 60 caminos por fila, dic-2026 a dic-2034.

| Mundo | Regla | Media vs DCA | Mediana | p10 | Peor | Pierde |
|---|---|---|---|---|---|---|
| Con ciclo (amplitud real) | elegida | +153.1% | +139.6% | +79.6% | +41.5% | 0/60 |
| Con ciclo (amplitud real) | original (3% fijo + tercios) | +111.2% | +99.6% | +62.5% | +21.8% | 0/60 |
| Con ciclo (ciclos a la mitad) | elegida | +131.6% | +123.4% | +99.4% | +88.7% | 0/60 |
| Con ciclo (ciclos a la mitad) | original (3% fijo + tercios) | +106.9% | +105.9% | +81.5% | +66.5% | 0/60 |
| Sin ciclo, deriva 25%/año | elegida | -2.8% | -13.2% | -34.7% | -49.5% | 35/60 |
| Sin ciclo, deriva 25%/año | original (3% fijo + tercios) | -1.8% | -5.3% | -30.4% | -39.9% | 35/60 |
| Sin ciclo, deriva 10%/año | elegida | +4.7% | -1.7% | -31.8% | -50.4% | 31/60 |
| Sin ciclo, deriva 10%/año | original (3% fijo + tercios) | +4.1% | +3.0% | -26.7% | -40.5% | 28/60 |
| Sin ciclo, volatilidad a la mitad | elegida | -13.4% | -10.1% | -36.8% | -47.1% | 51/60 |
| Sin ciclo, volatilidad a la mitad | original (3% fijo + tercios) | -11.2% | -9.0% | -31.3% | -43.8% | 50/60 |

_bootstrap: 120 s_

## Sensibilidad: cada parámetro movido alrededor del valor elegido

Elegida: historia 2016–26 +60.2% · simulaciones +42.9% (p10 -8.2%).

| Parámetro = valor | Historia 2016–26 | 2016–20 | 2020–24 | 2024–26 | Simulaciones | p10 |
|---|---|---|---|---|---|---|
| ventas.escala_inicio=0.005 | +56.8% (-3.5%) | +17.8% | +38.6% | +29.2% | +42.7% (-0.2%) | -8.0% |
| ventas.escala_inicio=0.015 | +63.5% (+3.3%) | +16.8% | +42.2% | +28.6% | +43.0% (+0.1%) | -8.5% |
| ventas.escala_inicio=0.02 | +66.7% (+6.5%) | +16.3% | +44.0% | +28.3% | +43.0% (+0.1%) | -8.8% |
| ventas.escala_paso=0.005 | +51.3% (-8.9%) | +17.3% | +36.8% | +29.5% | +41.4% (-1.5%) | -7.4% |
| ventas.escala_paso=0.015 | +65.4% (+5.2%) | +16.6% | +43.3% | +28.3% | +43.1% (+0.2%) | -8.6% |
| ventas.escala_paso=0.02 | +67.2% (+6.9%) | +16.0% | +44.6% | +28.0% | +43.1% (+0.2%) | -8.9% |
| ventas.escala_tope=0.04 | +54.4% (-5.9%) | +16.6% | +39.7% | +27.8% | +40.0% (-2.9%) | -7.2% |
| ventas.escala_tope=0.05 | +59.7% (-0.6%) | +17.0% | +40.5% | +28.9% | +41.9% (-1.0%) | -8.2% |
| ventas.escala_tope=0.07 | +60.5% (+0.2%) | +17.6% | +40.5% | +28.8% | +43.2% (+0.4%) | -8.4% |
| ventas.escala_tope=0.08 | +60.3% (+0.1%) | +17.6% | +40.5% | +28.7% | +43.5% (+0.6%) | -8.5% |
| recompra.escalones=[0.95, 0.85] | +62.7% (+2.5%) | +18.0% | +42.2% | +28.9% | +41.2% (-1.7%) | -8.2% |
| recompra.escalones=[0.9, 0.8] | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.9% (+0.0%) | -8.2% |
| recompra.escalones=[0.85, 0.75] | +57.0% (-3.3%) | +14.5% | +40.4% | +28.9% | +43.6% (+0.7%) | -8.2% |
| ventas.meses_desde_halving=[9, 24] | +66.3% (+6.1%) | +17.3% | +45.8% | +27.7% | +42.1% (-0.8%) | -9.8% |
| ventas.meses_desde_halving=[11, 24] | +52.9% (-7.3%) | +17.3% | +35.0% | +30.2% | +41.1% (-1.8%) | -7.5% |
| ventas.meses_desde_halving=[10, 22] | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.8% (-0.1%) | -8.2% |
| ventas.meses_desde_halving=[10, 26] | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.7% (-0.2%) | -9.1% |
| ventas.cerca_del_maximo=0.7 | +122.0% (+61.7%) | +34.0% | +52.8% | +27.9% | +42.8% (-0.1%) | -9.6% |
| ventas.cerca_del_maximo=0.8 | +50.7% (-9.6%) | +15.4% | +37.1% | +29.9% | +39.5% (-3.4%) | -6.4% |
| ventas.dias_media_giro=15 | +73.2% (+12.9%) | +17.3% | +45.2% | +28.9% | +43.1% (+0.2%) | -9.0% |
| ventas.dias_media_giro=25 | +60.6% (+0.4%) | +17.3% | +39.0% | +28.9% | +42.2% (-0.7%) | -8.8% |
| ventas.dias_euforia=60 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.8% (-0.1%) | -8.2% |
| ventas.dias_euforia=120 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.9% (+0.0%) | -8.2% |
| ventas.umbral_minimo=1.4 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +43.2% (+0.3%) | -8.2% |
| ventas.umbral_minimo=1.6 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.6% (-0.3%) | -7.9% |
| ventas.nucleo=0.45 | +63.4% (+3.1%) | +17.3% | +40.5% | +30.1% | +45.4% (+2.5%) | -8.7% |
| ventas.nucleo=0.55 | +56.6% (-3.6%) | +17.3% | +40.5% | +27.5% | +39.8% (-3.1%) | -7.9% |
| ventas.factor_ultimo_techo=0.5 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.9% (+0.0%) | -8.2% |
| ventas.factor_ultimo_techo=0.55 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.9% (+0.0%) | -8.2% |
| ventas.factor_ultimo_techo=0.6 | +59.5% (-0.7%) | +16.8% | +40.5% | +28.9% | +42.9% (+0.0%) | -8.2% |
| ventas.factor_techo_extrapolado=0.65 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.9% (-0.0%) | -8.2% |
| ventas.factor_techo_extrapolado=0.7 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.9% (+0.0%) | -8.2% |
| ventas.factor_techo_extrapolado=0.75 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.6% (-0.3%) | -8.2% |
| recompra.factor_piso_extrapolado=1.15 | +60.3% (+0.0%) | +17.3% | +40.5% | +28.9% | +43.1% (+0.2%) | -8.2% |
| recompra.factor_piso_extrapolado=1.25 | +60.2% (+0.0%) | +17.3% | +40.5% | +28.9% | +42.9% (+0.0%) | -8.2% |
| recompra.factor_piso_extrapolado=1.35 | +61.0% (+0.7%) | +17.3% | +41.3% | +28.9% | +41.4% (-1.5%) | -8.2% |
| recompra.red_seguridad_meses=30 | +60.9% (+0.7%) | +17.6% | +40.8% | +28.9% | +40.5% (-2.4%) | -9.3% |
| recompra.red_seguridad_meses=36 | +59.1% (-1.1%) | +17.0% | +39.6% | +28.9% | +45.3% (+2.5%) | -2.6% |

_sensibilidad: 781 s_


## Agregados a mano

- **Datos atrasados, por período** (decidir con datos de 0 a 5 días antes): 2016–20 entre +16% y +41%, 2020–24 entre +40% y +55%, 2024–26 entre +27% y +30%. La historia es muy sensible a un día de diferencia: diferencias de menos de ~10 puntos entre reglas no son señal.
- **Red de seguridad en el mes 36** (en vez del 33): mejora la suite de escenarios (p10 −6,1% → −1,7%) pero en la historia remezclada queda igual (con ciclo +152% vs +153%; sin ciclo, dentro del ruido). No se activa.
