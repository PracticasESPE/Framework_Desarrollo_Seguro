// Matriz de trazabilidad: requisito → decisión → microservicio → archivos → pruebas → controles.
// Una fila por requisito, también los que no llegan a ningún sitio: un hueco tiene que verse.
MATCH (:Ejecucion {id: $ejecucion_id})-[:TIENE_REQUISITO]->(r:Requisito)
RETURN r.id AS id, r.tipo AS tipo, r.texto AS texto,
       coalesce(r.transversal, false) AS transversal,
       COLLECT { MATCH (r)-[:ORIGINA]->(d:Decision)
                 RETURN DISTINCT d.id ORDER BY d.id } AS decisiones,
       COLLECT { MATCH (r)-[:IMPLEMENTA_EN]->(c:Componente)
                 RETURN DISTINCT c.id ORDER BY c.id } AS servicios,
       COLLECT { MATCH (r)-[:IMPLEMENTADO_POR]->(a:Archivo)
                 RETURN DISTINCT a.ruta ORDER BY a.ruta } AS archivos,
       COLLECT { MATCH (r)-[p:PENDIENTE_EN]->(a:Archivo)
                 RETURN {archivo: a.ruta, detalle: p.detalle} ORDER BY a.ruta } AS pendientes,
       COLLECT { MATCH (r)-[:IMPLEMENTA_EN]->(c:Componente)<-[:VERIFICA]-(p:Prueba)
                 RETURN {id: p.id, tipo: p.tipo, servicio: c.id, total: p.total,
                         fallidas: p.fallidas} ORDER BY p.id } AS pruebas,
       COLLECT { MATCH (r)-[:EXIGE]->(k:Control)
                 RETURN DISTINCT k.id ORDER BY k.id } AS controles
ORDER BY r.orden, r.id
