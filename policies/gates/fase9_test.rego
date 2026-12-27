package gates.fase9_test

import rego.v1

import data.gates.fase9

limpio := {
	"pruebas": {"total": 16, "fallidas": 0},
	"cobertura": {"porcentaje": 84.5},
	"errores_500": 0,
}

reglas(decision) := {b.regla | some b in decision.bloqueantes}

test_limpio_aprueba if {
	d := fase9.decision with input as limpio
	d.aprobado
	count(d.bloqueantes) == 0
}

test_sin_pruebas_bloquea if {
	d := fase9.decision with input as object.union(limpio, {"pruebas": {"total": 0, "fallidas": 0}})
	not d.aprobado
	"fase9.pruebas" in reglas(d)
}

test_pruebas_fallidas_bloquean if {
	d := fase9.decision with input as object.union(limpio, {"pruebas": {"total": 16, "fallidas": 2}})
	not d.aprobado
	"fase9.pruebas" in reglas(d)
}

test_sin_resultado_de_pruebas_bloquea if {
	d := fase9.decision with input as object.remove(limpio, ["pruebas"])
	not d.aprobado
	"fase9.pruebas" in reglas(d)
}

test_cobertura_bajo_el_minimo_bloquea if {
	d := fase9.decision with input as object.union(limpio, {"cobertura": {"porcentaje": 79.9}})
	not d.aprobado
	"fase9.cobertura" in reglas(d)
}

test_cobertura_en_el_minimo_aprueba if {
	d := fase9.decision with input as object.union(limpio, {"cobertura": {"porcentaje": 80}})
	d.aprobado
}

test_sin_cobertura_medida_bloquea if {
	d := fase9.decision with input as object.remove(limpio, ["cobertura"])
	not d.aprobado
	"fase9.cobertura" in reglas(d)
}

test_errores_500_bloquean if {
	d := fase9.decision with input as object.union(limpio, {"errores_500": 1})
	not d.aprobado
	"fase9.errores_500" in reglas(d)
}

test_sin_medir_errores_500_bloquea if {
	d := fase9.decision with input as object.remove(limpio, ["errores_500"])
	not d.aprobado
	"fase9.errores_500" in reglas(d)
}

test_criterios_listan_los_tres_y_aprobado_los_cumple if {
	d := fase9.decision with input as limpio
	count(d.criterios) == 3
	every c in d.criterios { c.cumple }
}
