# Criterios de vigilancia de incidencias

> Criterios académicos definidos para este prototipo. No son normativa oficial.

## CR-INC-01: Incidencia que afecta a varios servicios

**Qué detecta:** una incidencia publicada (Adif/Renfe vía Trenalia) de gravedad 2 o superior (obras, suspensiones o afecciones al servicio), con ubicación conocida, y dos o más trenes situados a 10 km o menos. Si la incidencia no publica coordenadas, el sistema la ubica buscando en su texto el nombre de una estación de la base de datos oficial del IGN.

**Niveles:** aviso con 2 o 3 trenes en el entorno; crítico con 4 o más.

**Por qué importa:** una incidencia en la infraestructura (limitación temporal de velocidad, avería de instalaciones, obras) o en material rodante (tren detenido) puede afectar a todos los servicios que pasan por ese tramo. Cuantos más trenes hay en el entorno, mayor es la posible propagación de retrasos.

**Comprobaciones recomendadas para la persona operadora:**
1. Leer el texto original de la incidencia y su línea afectada.
2. Revisar el retraso de cada tren del entorno: si crecen a la vez, se confirma la afección (CR-RET-02).
3. Identificar trenes que se dirigen hacia la zona y aún no han llegado.
4. Registrar la revisión de la alerta. La gestión real de la circulación corresponde al centro de regulación del administrador de infraestructura.

**Limitaciones:** la proximidad geográfica no confirma que el tren circule por la vía afectada. Las incidencias sin coordenadas no generan esta alerta y deben revisarse en la lista de incidencias.

## CR-INC-02: Incidencia sin ubicación

**Qué detecta:** incidencias activas cuyo origen no publica coordenadas.

**Qué hacer:** revisar el texto de la incidencia y la línea indicada para identificar manualmente los servicios afectados. El asistente puede listar estas incidencias pero no debe inventar su ubicación.
