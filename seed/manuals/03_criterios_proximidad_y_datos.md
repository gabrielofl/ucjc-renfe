# Criterios de proximidad y calidad del dato

> Criterios académicos definidos para este prototipo. No son normativa oficial.

## CR-PRX-01: Posiciones publicadas muy próximas

**Qué detecta:** dos trenes cuyas posiciones publicadas están a 2 km o menos.

**Interpretación correcta:** es una **comprobación de calidad del dato**, no una evaluación de riesgo. La separación real entre trenes está garantizada por los sistemas de señalización y protección (bloqueos, ERTMS/ETCS, ASFA, LZB), que este prototipo no ve. Dos posiciones próximas suelen deberse a trenes en vías paralelas, en una estación, en doble composición o a posiciones GPS desactualizadas.

**Comprobaciones recomendadas:**
1. Comprobar si ambos están en una estación o en un tramo de doble vía.
2. Comprobar la antigüedad de cada posición.
3. Nunca deducir de esta alerta que exista vía compartida ni riesgo de colisión.

## CR-DAT-01: Fuente de datos degradada o sin datos

**Qué detecta:** la fuente en vivo no responde, devuelve errores o no devuelve trenes.

**Por qué importa:** sin datos frescos, las demás alertas dejan de ser fiables. El sistema pasa al modo offline (simulación) si así está configurado y lo indica en la cabecera.

**Comprobaciones recomendadas:** revisar el panel de monitorización (última captura, latencia y errores por fuente) y no tomar como actuales los datos antiguos.
