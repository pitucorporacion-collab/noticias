# Noticias

Aplicación Android para recibir comandos A–E desde una PC en la misma red local.

## Estado

Este repositorio contiene el primer esqueleto del receptor Android. El siguiente hito es incorporar el servidor HTTP local y validar la recepción de comandos desde la PC. La integración de vibración con el reloj requiere un receptor compatible en el reloj y se implementará como etapa separada.

## Comandos previstos

- `A`: un pulso
- `B`: dos pulsos
- `C`: tres pulsos
- `D`: cuatro pulsos
- `E`: cinco pulsos

## Seguridad

El receptor debe limitarse a la red local y utilizar un token compartido. No exponer el puerto directamente a Internet.
