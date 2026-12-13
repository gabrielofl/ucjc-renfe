# Criterios de vigilancia de retrasos

> Criterios académicos definidos para este prototipo, inspirados en prácticas habituales de seguimiento de puntualidad. No son normativa oficial.

## CR-RET-01: Retraso elevado (15 minutos o más)

**Qué detecta:** un tren cuyo último retraso publicado es igual o superior a 15 minutos.

**Niveles:** aviso (warning) a partir de 15 minutos; crítico a partir de 30 minutos.

**Por qué importa:** en alta velocidad y larga distancia, 15 minutos es el umbral habitual a partir del cual un retraso afecta a enlaces, a la ocupación de andenes y puede dar lugar a compensaciones a viajeros. Por encima de 30 minutos suele estar relacionado con una incidencia y no con una variación normal.

**Comprobaciones recomendadas para la persona operadora:**
1. Revisar si hay una incidencia activa cerca de la posición del tren (criterio CR-INC-01).
2. Comprobar si el retraso es puntual o crece en muestras sucesivas (criterio CR-RET-02).
3. Identificar otros trenes en el mismo corredor que puedan verse afectados.
4. Registrar la revisión de la alerta en el panel con una nota.

## CR-RET-02: Retraso creciente (propagación)

**Qué detecta:** un tren cuyo retraso no deja de aumentar en al menos tres muestras consecutivas dentro de una ventana de 30 minutos, con un aumento total de 5 minutos o más.

**Por qué importa:** un retraso que crece indica que la causa sigue activa (limitación de velocidad, ocupación de vía, problema de material) y puede propagarse a los trenes que lo siguen en el mismo corredor o a los que comparten material en su siguiente servicio.

**Comprobaciones recomendadas:**
1. Comparar con otros trenes del mismo corredor: si varios crecen a la vez, la causa probablemente está en la infraestructura.
2. Buscar incidencias publicadas en la línea (CR-INC-01).
3. Vigilar el tren en las siguientes actualizaciones; si supera 30 minutos pasa a nivel crítico (CR-RET-01).

## CR-RET-03: Retraso anómalo respecto a la flota

**Qué detecta:** un tren con al menos 10 minutos de retraso cuya puntuación z respecto al resto de la flota en ese momento es 2,5 o mayor.

**Por qué importa:** separa los retrasos excepcionales de una degradación general de la red. Si toda la red va con retraso, este criterio no se activa; si un único tren se desvía mucho, sí.

**Comprobaciones recomendadas:** revisar el contexto del tren concreto (origen, destino, próxima estación) y si existe una incidencia cercana. Es un nivel informativo.
