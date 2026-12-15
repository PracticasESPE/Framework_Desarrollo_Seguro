# Criterios de paso de la fase 9 (pruebas end-to-end): decisión que OPA toma sobre los resultados
# de las pruebas del sistema generado. Cubre tres criterios: pruebas, cobertura y errores 500.
#
# Umbral de cobertura: 80 % (propuesta del equipo; se confirma antes de usarla en la entrega).
#
# Entrada (la arma el motor a partir del resultado de pytest/Jest y del reporte de cobertura):
#   {
#     "pruebas":    {"total": 16, "fallidas": 0},
#     "cobertura":  {"porcentaje": 84.5},        # opcional: si falta, se bloquea
#     "errores_500": 0                            # respuestas 500 en las pruebas de integracion
#   }
#
# Salida: data.gates.fase9.decision, con "criterios" (cada regla evaluada) como en los gates.
package gates.fase9

import rego.v1

umbral_cobertura := 80

default aprobado := false

aprobado if count(bloqueantes) == 0

hay_pruebas if input.pruebas.total > 0

# --- Bloqueantes ---------------------------------------------------------------------------

bloqueantes contains b if {
	not hay_pruebas
	b := {
		"regla": "fase9.pruebas",
		"motivo": "La fase 9 no ejecuto ninguna prueba",
	}
}

bloqueantes contains b if {
	hay_pruebas
	input.pruebas.fallidas > 0
	b := {
		"regla": "fase9.pruebas",
		"motivo": sprintf("Fallaron %d de %d pruebas", [input.pruebas.fallidas, input.pruebas.total]),
	}
}

bloqueantes contains b if {
	not input.cobertura.porcentaje
	b := {
		"regla": "fase9.cobertura",
		"motivo": "No hay cobertura medida",
	}
}

bloqueantes contains b if {
	input.cobertura.porcentaje < umbral_cobertura
	b := {
		"regla": "fase9.cobertura",
		"motivo": sprintf("Cobertura %v%% por debajo del minimo de %d%%", [input.cobertura.porcentaje, umbral_cobertura]),
	}
}

bloqueantes contains b if {
	not input.errores_500
	b := {
		"regla": "fase9.errores_500",
		"motivo": "No se midieron los errores 500",
	}
}

bloqueantes contains b if {
	input.errores_500 > 0
	b := {
		"regla": "fase9.errores_500",
		"motivo": sprintf("%d respuestas 500 en las pruebas de integracion", [input.errores_500]),
	}
}

# --- Criterios evaluados (aprobación y rechazo quedan justificados) ------------------------

criterios := [
	{
		"regla": "fase9.pruebas",
		"cumple": count([b | some b in bloqueantes; b.regla == "fase9.pruebas"]) == 0,
		"detalle": "Hay pruebas y ninguna falla",
	},
	{
		"regla": "fase9.cobertura",
		"cumple": count([b | some b in bloqueantes; b.regla == "fase9.cobertura"]) == 0,
		"detalle": sprintf("Cobertura de al menos %d%%", [umbral_cobertura]),
	},
	{
		"regla": "fase9.errores_500",
		"cumple": count([b | some b in bloqueantes; b.regla == "fase9.errores_500"]) == 0,
		"detalle": "Ninguna respuesta 500 en las pruebas de integracion",
	},
]

justificacion := "Fase 9 aprobada: pruebas, cobertura y errores 500 cumplen los criterios" if aprobado

justificacion := sprintf("Fase 9 rechazada: %d bloqueante(s)", [count(bloqueantes)]) if not aprobado

decision := {
	"fase": 9,
	"aprobado": aprobado,
	"bloqueantes": [b | some b in bloqueantes],
	"criterios": criterios,
	"justificacion": justificacion,
}
