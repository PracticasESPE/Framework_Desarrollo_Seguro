# Pruebas de las políticas: conftest verify --policy policies/integracion
package integracion.compose

import rego.v1

digest := "@sha256:0000000000000000000000000000000000000000000000000000000000000000"

compose_base := {"services": {"api": {
	"image": concat("", ["node:22", digest]),
	"ports": ["127.0.0.1:3000:3000"],
	"healthcheck": {"test": ["CMD", "true"]},
	"security_opt": ["no-new-privileges:true"],
	"user": "1000:1000",
	"read_only": true,
}}}

con_servicio(extra) := {"services": {"api": object.union(compose_base.services.api, extra)}}

# ---- Un compose correcto no genera mensajes ----

test_compose_correcto_sin_deny if count(deny) == 0 with input as compose_base

test_compose_correcto_sin_warn if count(warn) == 0 with input as compose_base

# ---- deny ----

test_privileged if count(deny) == 1 with input as con_servicio({"privileged": true})

test_network_host if count(deny) == 1 with input as con_servicio({"network_mode": "host"})

test_docker_sock if count(deny) == 1 with input as con_servicio({"volumes": ["/var/run/docker.sock:/var/run/docker.sock"]})

test_montaje_de_raiz if count(deny) == 1 with input as con_servicio({"volumes": ["/:/host"]})

test_volumen_relativo_permitido if count(deny) == 0 with input as con_servicio({"volumes": ["./datos:/datos"]})

test_puerto_publico if count(deny) == 1 with input as con_servicio({"ports": ["3000:3000"]})

test_puerto_numerico if count(deny) == 1 with input as con_servicio({"ports": [3000]})

test_puerto_largo_sin_host_ip if count(deny) == 1 with input as con_servicio({"ports": [{"target": 3000, "published": 3000}]})

test_puerto_largo_loopback if count(deny) == 0 with input as con_servicio({"ports": [{"target": 3000, "published": 3000, "host_ip": "127.0.0.1"}]})

test_imagen_latest if count(deny) == 1 with input as con_servicio({"image": "node:latest"})

test_imagen_sin_etiqueta if count(deny) == 1 with input as con_servicio({"image": "node"})

test_imagen_de_registro_con_puerto_sin_etiqueta if count(deny) == 1 with input as con_servicio({"image": "localhost:5000/app"})

test_imagen_con_digest_permitida if count(deny) == 0 with input as con_servicio({"image": concat("", ["node", digest])})

test_secreto_escrito_en_el_archivo if count(deny) == 1 with input as con_servicio({"environment": {"DB_PASSWORD": "1234"}})

test_secreto_en_lista if count(deny) == 1 with input as con_servicio({"environment": ["API_TOKEN=abc"]})

test_secreto_interpolado_permitido if count(deny) == 0 with input as con_servicio({"environment": {"DB_PASSWORD": "${DB_PASSWORD:?falta}"}})

test_secreto_mezclado_permitido if count(deny) == 0 with input as con_servicio({"environment": {"NEO4J_AUTH": "neo4j/${NEO4J_PASSWORD:?falta}"}})

test_secreto_por_archivo_permitido if count(deny) == 0 with input as con_servicio({"environment": {"DB_PASSWORD_FILE": "/run/secrets/db"}})

test_capacidad_peligrosa if count(deny) == 1 with input as con_servicio({"cap_add": ["SYS_ADMIN"]})

test_seccomp_sin_restricciones if count(deny) == 1 with input as con_servicio({"security_opt": ["seccomp:unconfined"]})

# Redes separadas: solo la variable apunta a la base ajena.
test_base_de_otro_servicio if count(deny) == 1 with input as {"services": {
	"usuarios": object.union(compose_base.services.api, {
		"environment": {"DATABASE_URL": "postgresql://u:${P}@pagos-db:5432/x"},
		"networks": ["usuarios-datos"],
	}),
	"usuarios-db": base("usuarios-datos"),
	"pagos-db": base("pagos-datos"),
}}

# Database per Service en la red: cada base, en una red interna solo con su servicio.
base(red) := object.union(bd_suelta, {"networks": [red]})

bd_suelta := {"image": concat("", ["postgres:16", digest]), "user": "70", "read_only": true}

con_redes(servicios) := {
	"services": servicios,
	"networks": {"usuarios-datos": {"internal": true}, "pagos-datos": {"internal": true}, "gateway": {}},
}

servicio_en(redes) := object.union(compose_base.services.api, {"networks": redes})

test_redes_separadas_permitidas if count(deny) == 0 with input as con_redes({
	"usuarios": servicio_en(["gateway", "usuarios-datos"]),
	"usuarios-db": base("usuarios-datos"),
	"pagos": servicio_en({"gateway": {}, "pagos-datos": {}}),
	"pagos-db": base("pagos-datos"),
})

test_servicio_en_la_red_de_la_base_de_otro if {
	denegados := deny with input as con_redes({
		"usuarios": servicio_en(["gateway", "usuarios-datos", "pagos-datos"]),
		"usuarios-db": base("usuarios-datos"),
		"pagos": servicio_en(["gateway", "pagos-datos"]),
		"pagos-db": base("pagos-datos"),
	})
	denegados == {"[usuarios] comparte la red 'pagos-datos' con la base 'pagos-db' de otro servicio; cada base va en una red solo con su servicio (Database per Service)"}
}

test_dos_bases_en_la_misma_red if count(deny) == 2 with input as con_redes({
	"usuarios": servicio_en(["usuarios-datos"]),
	"usuarios-db": base("datos"),
	"pagos": servicio_en(["pagos-datos"]),
	"pagos-db": base("datos"),
})

# Sin "networks", todos van a la red "default": cada servicio ve la base del otro y las bases se ven.
test_todo_en_la_red_por_defecto if count(deny) == 4 with input as {"services": {
	"usuarios": compose_base.services.api,
	"usuarios-db": bd_suelta,
	"pagos": compose_base.services.api,
	"pagos-db": bd_suelta,
}}

# La infraestructura (Keycloak, el gateway) no es otro servicio con datos: aquí no bloquea.
test_infraestructura_en_la_red_de_una_base if count(deny) == 0 with input as {"services": {
	"keycloak": compose_base.services.api,
	"usuarios": compose_base.services.api,
	"usuarios-db": bd_suelta,
}}

test_base_propia_permitida if count(deny) == 0 with input as {"services": {
	"usuarios": object.union(compose_base.services.api, {"environment": {"DATABASE_URL": "postgresql://u:${P}@usuarios-db:5432/x"}}),
	"usuarios-db": bd_suelta,
}}

# ---- warn ----

test_aviso_sin_healthcheck if {
	servicio := object.remove(compose_base.services.api, ["healthcheck"])
	count(warn) == 1 with input as {"services": {"api": servicio}}
}

test_aviso_sin_no_new_privileges if {
	servicio := object.remove(compose_base.services.api, ["security_opt"])
	count(warn) == 1 with input as {"services": {"api": servicio}}
}

test_aviso_imagen_sin_digest if count(warn) == 1 with input as con_servicio({"image": "node:22"})

test_aviso_base_en_red_no_interna if {
	avisos := warn with input as {
		"services": {
			"usuarios": servicio_en(["usuarios-datos"]),
			"usuarios-db": object.union(base("usuarios-datos"), {
				"healthcheck": {"test": ["CMD", "true"]},
				"security_opt": ["no-new-privileges:true"],
			}),
		},
		"networks": {"usuarios-datos": {}},
	}
	avisos == {"[usuarios-db] la red 'usuarios-datos' no es interna (internal: true): la base podría salir a Internet"}
}

test_sin_aviso_con_red_interna if count(warn) == 0 with input as {
	"services": {
		"usuarios": servicio_en(["usuarios-datos"]),
		"usuarios-db": object.union(base("usuarios-datos"), {
			"healthcheck": {"test": ["CMD", "true"]},
			"security_opt": ["no-new-privileges:true"],
		}),
	},
	"networks": {"usuarios-datos": {"internal": true}},
}

test_aviso_keycloak_start_dev if {
	count(warn) == 1 with input as con_servicio({
		"image": concat("", ["quay.io/keycloak/keycloak:26.7.3", digest]),
		"command": ["start-dev"],
	})
}

# ---- v2: sin root ----

sin(campos) := {"services": {"api": object.remove(compose_base.services.api, campos)}}

keycloak(extra) := con_servicio(object.union(
	{"image": concat("", ["quay.io/keycloak/keycloak:26.7.3", digest]), "command": ["start-dev"]},
	extra,
))

test_sin_usuario_declarado if {
	denegados := deny with input as sin(["user"])
	denegados == {"[api] sin 'user': no consta que corra sin root; declara un usuario sin privilegios"}
}

test_usuario_root_por_nombre if count(deny) == 1 with input as con_servicio({"user": "root"})

test_usuario_root_por_uid if count(deny) == 1 with input as con_servicio({"user": "0:1000"})

test_usuario_root_numerico if count(deny) == 1 with input as con_servicio({"user": 0})

test_usuario_root_con_ceros if count(deny) == 1 with input as con_servicio({"user": "00"})

test_usuario_vacio if count(deny) == 1 with input as con_servicio({"user": ""})

# Con ${VAR} no se sabe con qué usuario arrancará.
test_usuario_interpolado if count(deny) == 1 with input as con_servicio({"user": "${UID:-1000}"})

# Un nombre lo resuelve el /etc/passwd de la imagen que arranque, donde podría ser UID 0.
test_cuenta_por_nombre if count(deny) == 1 with input as con_servicio({"image": concat("", ["postgres:17-alpine", digest]), "user": "postgres"})

test_gancho_con_cuenta_por_nombre if count(deny) == 1 with input as con_servicio({"post_start": [{"command": "x", "user": "postgres"}]})

# Valores que Compose convierte o completa después de que la política los lea.
test_privileged_como_texto if count(deny) == 1 with input as con_servicio({"privileged": "true"})

test_privileged_false_permitido if count(deny) == 0 with input as con_servicio({"privileged": false})

test_network_mode_interpolado if count(deny) == 1 with input as con_servicio({"network_mode": "${RED:-host}"})

test_volumen_interpolado if count(deny) == 1 with input as con_servicio({"volumes": ["${S:-/var/run/docker.sock}:/s"]})

test_volumen_largo_interpolado if count(deny) == 1 with input as con_servicio({"volumes": [{"type": "bind", "source": "${S}", "target": "/s"}]})

test_capacidad_interpolada if count(deny) == 1 with input as con_servicio({"cap_add": ["${CAP:-SYS_ADMIN}"]})

test_security_opt_interpolado if count(deny) == 1 with input as object.union(compose_base, {"services": {"api": object.union(compose_base.services.api, {"security_opt": ["no-new-privileges:true", "${OPCION}"]})}})

test_grupo_0_permitido if count(deny) == 0 with input as con_servicio({"user": "1000:0"})

# "user:" sin valor, "+0" (Docker lo lee como 0) y nombres que no se sabe qué UID tienen.
test_usuario_nulo if count(deny) == 1 with input as con_servicio({"user": null})

test_usuario_root_con_signo if count(deny) == 1 with input as con_servicio({"user": "+0:+0"})

test_usuario_por_nombre_desconocido if count(deny) == 1 with input as con_servicio({"user": "app"})

# ---- v2: los ganchos ejecutan comandos con usuario y privilegios propios ----

test_gancho_como_root if count(deny) == 1 with input as con_servicio({"post_start": [{"command": "x", "user": "root"}]})

test_gancho_privilegiado if count(deny) == 1 with input as con_servicio({"pre_stop": [{"command": "x", "privileged": true}]})

test_gancho_de_watch_como_root if {
	count(deny) == 1 with input as con_servicio({"develop": {"watch": [{"action": "sync+exec", "exec": {"command": "x", "user": "0"}}]}})
}

test_gancho_con_el_usuario_del_servicio if count(deny) == 0 with input as con_servicio({"post_start": [{"command": "x"}]})

# ---- v2: lo que viene de otro archivo no se puede revisar ----

test_include_bloqueado if count(deny) == 1 with input as object.union(compose_base, {"include": ["otro.yml"]})

test_extends_bloqueado if count(deny) == 1 with input as con_servicio({"extends": {"file": "otro.yml", "service": "x"}})

# ---- Montajes del host y capacidades escritos de otra forma ----

test_montaje_de_run if count(deny) == 1 with input as con_servicio({"volumes": ["/run:/anfitrion"]})

test_montaje_con_barra_final if count(deny) == 1 with input as con_servicio({"volumes": ["/var/run/:/anfitrion"]})

test_montaje_con_barras_repetidas if count(deny) == 1 with input as con_servicio({"volumes": ["//etc:/anfitrion"]})

test_montaje_dentro_de_una_ruta_prohibida if count(deny) == 1 with input as con_servicio({"volumes": ["/var/lib/docker/volumes:/anfitrion"]})

test_montaje_de_var if count(deny) == 1 with input as con_servicio({"volumes": ["/var:/anfitrion"]})

test_montaje_con_punto if count(deny) == 1 with input as con_servicio({"volumes": ["/./etc:/anfitrion"]})

test_montaje_que_sube_de_carpeta if count(deny) == 1 with input as con_servicio({"volumes": ["../..:/anfitrion"]})

test_montaje_de_datos_permitido if count(deny) == 0 with input as con_servicio({"volumes": ["/srv/datos:/datos"]})

test_capacidad_con_prefijo if count(deny) == 1 with input as con_servicio({"cap_add": ["CAP_SYS_ADMIN"]})

# ---- v2: solo lectura ----

test_sin_solo_lectura if {
	denegados := deny with input as sin(["read_only"])
	denegados == {"[api] sin 'read_only: true': un atacante podría escribir en el contenedor; usa tmpfs o volúmenes para lo que deba cambiar"}
}

test_solo_lectura_en_false if count(deny) == 1 with input as con_servicio({"read_only": false})

test_keycloak_start_dev_es_una_excepcion if {
	compose := keycloak({"read_only": false})
	count(deny) == 0 with input as compose
	avisos := warn with input as compose
	"[api] escribe en su sistema de archivos (excepción: start-dev reconstruye Quarkus al arrancar)" in avisos
}

test_keycloak_en_produccion_no_es_una_excepcion if count(deny) == 1 with input as keycloak({"read_only": false, "command": ["start", "--optimized"]})

test_la_excepcion_no_vale_para_una_imagen_parecida if count(deny) == 1 with input as keycloak({"read_only": false, "image": concat("", ["mio/keycloak:1", digest])})

test_la_excepcion_admite_el_comando_como_texto if count(deny) == 0 with input as keycloak({"read_only": false, "command": "start-dev --import-realm"})

test_la_excepcion_exige_start_dev_como_primer_argumento if count(deny) == 1 with input as keycloak({"read_only": false, "command": ["start", "--optimized", "--x=start-dev"]})

test_la_excepcion_no_vale_con_el_comando_interpolado if count(deny) == 1 with input as keycloak({"read_only": false, "command": "${KC:-start-dev}"})

test_la_excepcion_no_vale_con_otro_entrypoint if count(deny) == 1 with input as keycloak({"read_only": false, "entrypoint": ["/bin/sh", "-c"]})

test_la_excepcion_no_vale_si_se_construye_la_imagen if count(deny) == 1 with input as keycloak({"read_only": false, "build": "./otra"})

# Sin digest, otra imagen con ese nombre podría ocupar su sitio.
test_la_excepcion_exige_digest if count(deny) == 1 with input as keycloak({"read_only": false, "image": "quay.io/keycloak/keycloak:26.7.3"})

test_la_excepcion_no_permite_root if count(deny) == 1 with input as keycloak({"read_only": false, "user": "root"})
