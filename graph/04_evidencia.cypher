// Evidencia de una ejecución para la matriz de trazabilidad (plan técnico, sección 9.3).
// (:Requisito)-[:IMPLEMENTADO_POR]->(:Archivo)   el archivo con la lógica que lo cumple
// (:Requisito)-[:PENDIENTE_EN {detalle}]->(:Archivo)
// (:Requisito)-[:EXIGE]->(:Control)
// (:Prueba)-[:VERIFICA]->(:Componente)

CREATE CONSTRAINT prueba_ejecucion IF NOT EXISTS
FOR (n:Prueba) REQUIRE (n.ejecucion_id, n.id) IS UNIQUE;
