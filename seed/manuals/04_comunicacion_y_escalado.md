# Comunicación y escalado de alertas

> Guía académica para el uso del panel. No es un procedimiento operativo real.

## Ciclo de vida de una alerta

1. **Abierta:** el sistema detecta la condición en la última captura.
2. **Revisada:** una persona la ha leído y ha añadido una nota (revisión humana, *human in the loop*).
3. **Cerrada:** la condición ha desaparecido en una captura posterior. Si vuelve a darse, la alerta se reabre.

## Prioridad de atención

- **Crítico:** revisar primero. Retrasos de 30 minutos o más, o incidencias con 4 o más trenes en el entorno.
- **Aviso:** revisar en cuanto sea posible. Retrasos de 15 a 29 minutos, retrasos crecientes, incidencias con 2 o 3 trenes.
- **Informativo:** contexto y calidad del dato. Proximidades y retrasos anómalos moderados.

## Escalado

En un entorno real, la persona operadora comunicaría la situación por los canales establecidos (centro de regulación de circulación, centro de gestión de red H24 de Adif, centro de control de la empresa ferroviaria). Este prototipo **no** se comunica con ninguno de ellos: solo registra la revisión localmente.

## Buenas prácticas al consultar al asistente

- Preguntar por un tren o una alerta concreta: «¿Por qué hay una alerta en el AVE 03141?».
- Pedir el criterio aplicable: «¿Qué criterio aplica a un retraso creciente?».
- Verificar siempre la fuente citada.
