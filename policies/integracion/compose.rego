# Políticas de integración para Docker Compose (Gate 2, Conftest).
# Uso: conftest test docker-compose.yml --policy policies/integracion --namespace integracion.compose
#   deny = bloquea el pipeline; warn = aviso (no bloquea).
package integracion.compose

import rego.v1

# ---------- Utilidades ----------

# Variables de entorno de un servicio como mapa nombre -> valor (admite lista "K=V" y mapa).
variables(svc) := vars if {
	is_object(svc.environment)
	vars := {k: sprintf("%v", [v]) | some k, v in svc.environment}
}

variables(svc) := vars if {
	is_array(svc.environment)
	vars := {k: v |
		some entrada in svc.environment
		partes := split(entrada, "=")
		k := partes[0]
		v := concat("=", array.slice(partes, 1, count(partes)))
	}
}

variables(svc) := {} if not svc.environment

nombre_variable_sensible(k) if regex.match(`(pass|pwd|secret|token|api[_-]?key|private[_-]?key|auth)`, lower(k))

# Origen de un volumen: "ruta:destino[:modo]" o {source: ruta}.
origen_volumen(v) := split(v, ":")[0] if is_string(v)

origen_volumen(v) := v.source if is_object(v)

texto_puerto(p) := sprintf("%v", [p])

# Redes de un servicio (lista o mapa). Sin "networks", Compose lo pone en la red "default".
redes(svc) := {r | some r in svc.networks} if is_array(svc.networks)

redes(svc) := {r | some r, _ in svc.networks} if is_object(svc.networks)

redes(svc) := {"default"} if not svc.networks

# Otra base, u otro servicio que tiene su propia base "<servicio>-db".
con_datos_propios(nombre) if endswith(nombre, "-db")

con_datos_propios(nombre) if sprintf("%s-db", [nombre]) in object.keys(input.services)

red_interna(red) if input.networks[red].internal == true

# La parte del usuario de "usuario[:grupo]".
usuario(valor) := split(sprintf("%v", [valor]), ":")[0]

# Lista de lo permitido: solo un UID distinto de 0. Un nombre ("postgres") lo resuelve el
# /etc/passwd de la imagen que arranque, donde podría ser 0. Tampoco pasan "+0" (Docker lo lee como
# 0), "" ni ${VAR}.
uid_sin_root(valor) if regex.match(`^[1-9][0-9]*$`, usuario(valor))

# Los ganchos ejecutan comandos dentro del contenedor con su propio usuario y privilegios.
ganchos(svc) := array.concat(
	array.concat(object.get(svc, "post_start", []), object.get(svc, "pre_stop", [])),
	[vigilado.exec | some vigilado in object.get(svc, ["develop", "watch"], [])],
)

gancho_inseguro(gancho) if object.get(gancho, "privileged", false) != false

gancho_inseguro(gancho) if {
	"user" in object.keys(gancho)
	not uid_sin_root(gancho.user)
}

# Imágenes que no arrancan con el sistema de archivos en solo lectura. La excepción se revisa aquí,
# no la declara el Compose, y vale para ese repositorio exacto y esa forma de arrancarlo.
excepcion_de_escritura(svc) := "start-dev reconstruye Quarkus al arrancar" if {
	# Con digest: sin él, una imagen construida aquí con ese nombre ocuparía su sitio.
	contains(svc.image, "@sha256:")
	split(split(svc.image, "@")[0], ":")[0] == "quay.io/keycloak/keycloak"
	primer_argumento(svc.command) == "start-dev"
	not "entrypoint" in object.keys(svc)
	not "build" in object.keys(svc)
}

primer_argumento(comando) := comando[0] if is_array(comando)

primer_argumento(comando) := split(comando, " ")[0] if is_string(comando)

# ---------- Reglas que bloquean ----------

# Solo se admite "false": Compose también lee "true" como texto o desde ${VAR}.
deny contains msg if {
	some nombre, svc in input.services
	object.get(svc, "privileged", false) != false
	msg := sprintf("[%s] privileged da al contenedor acceso casi total al host", [nombre])
}

deny contains msg if {
	some nombre, svc in input.services
	contains(svc.network_mode, "$")
	msg := sprintf("[%s] network_mode '%s' no se puede comprobar: escríbelo sin ${VAR}", [nombre, svc.network_mode])
}

deny contains msg if {
	some nombre, svc in input.services
	some v in svc.volumes
	contains(origen_volumen(v), "$")
	msg := sprintf("[%s] el origen de un volumen usa ${VAR} y no se puede comprobar", [nombre])
}

deny contains msg if {
	some nombre, svc in input.services
	svc.network_mode == "host"
	msg := sprintf("[%s] network_mode: host elimina el aislamiento de red", [nombre])
}

# Prohibidas con todo lo que cuelga de ellas (/run y /var/run llevan el socket de Docker).
rutas_prohibidas := {"/etc", "/proc", "/sys", "/root", "/run", "/var/run", "/var/lib/docker"}

# Prohibidas solo tal cual: debajo hay carpetas de datos legítimas.
rutas_prohibidas_exactas := {"/", "/var", "/var/", "/var/lib", "/var/lib/"}

deny contains msg if {
	some nombre, svc in input.services
	some v in svc.volumes
	origen := origen_volumen(v)
	prohibido_el_montaje(origen)
	msg := sprintf("[%s] monta '%s' del host dentro del contenedor", [nombre, origen])
}

# "//etc" y "/etc" son la misma ruta.
sin_barras_repetidas(ruta) := regex.replace(ruta, `/+`, "/")

prohibido_el_montaje(origen) if sin_barras_repetidas(origen) in rutas_prohibidas_exactas

prohibido_el_montaje(origen) if {
	some ruta in rutas_prohibidas
	regex.match(sprintf(`^%s(/|$)`, [ruta]), sin_barras_repetidas(origen))
}

# "." y ".." permiten escribir una ruta prohibida de otra forma.
prohibido_el_montaje(origen) if ".." in split(origen, "/")

prohibido_el_montaje(origen) if contains(origen, "/./")

prohibido_el_montaje(origen) if endswith(origen, "docker.sock")

# Los puertos publicados solo escuchan en el equipo local (127.0.0.1 o ::1).
deny contains msg if {
	some nombre, svc in input.services
	some p in svc.ports
	is_string(p)
	not startswith(p, "127.0.0.1:")
	not startswith(p, "[::1]:")
	msg := sprintf("[%s] el puerto '%s' queda abierto a toda la red; usa '127.0.0.1:%s'", [nombre, p, p])
}

deny contains msg if {
	some nombre, svc in input.services
	some p in svc.ports
	is_number(p)
	msg := sprintf("[%s] el puerto '%s' queda abierto a toda la red; usa '127.0.0.1:%s:%s'", [nombre, texto_puerto(p), texto_puerto(p), texto_puerto(p)])
}

deny contains msg if {
	some nombre, svc in input.services
	some p in svc.ports
	is_object(p)
	not escucha_solo_en_local(p)
	msg := sprintf("[%s] el puerto %v queda abierto a toda la red; define host_ip: 127.0.0.1", [nombre, p.target])
}

# Se niega con una función: si host_ip no existe, la función no se cumple y "not" la detecta.
escucha_solo_en_local(p) if p.host_ip in {"127.0.0.1", "::1"}

# Imágenes con versión explícita.
deny contains msg if {
	some nombre, svc in input.services
	imagen := svc.image
	not contains(imagen, "@sha256:")
	etiqueta_prohibida(imagen)
	msg := sprintf("[%s] la imagen '%s' no tiene una versión fija (usa una etiqueta distinta de latest)", [nombre, imagen])
}

etiqueta_prohibida(imagen) if endswith(imagen, ":latest")

etiqueta_prohibida(imagen) if {
	segmentos := split(imagen, "/")
	not contains(segmentos[count(segmentos) - 1], ":")
}

# Secretos solo por interpolación (${VAR} desde .env), nunca escritos en el archivo.
deny contains msg if {
	some nombre, svc in input.services
	some k, v in variables(svc)
	nombre_variable_sensible(k)
	not endswith(upper(k), "_FILE")
	v != ""
	not contains(v, "${")
	msg := sprintf("[%s] la variable %s tiene un valor escrito en el archivo; usa ${%s} desde .env", [nombre, k, k])
}

# Capacidades y perfiles de seguridad peligrosos.
capacidades_prohibidas := {"ALL", "SYS_ADMIN", "SYS_PTRACE", "SYS_MODULE", "NET_ADMIN"}

deny contains msg if {
	some nombre, svc in input.services
	some c in svc.cap_add
	capacidad_prohibida(c)
	msg := sprintf("[%s] cap_add %s concede privilegios del kernel que no necesita", [nombre, c])
}

deny contains msg if {
	some nombre, svc in input.services
	some o in svc.security_opt
	opcion_insegura(o)
	msg := sprintf("[%s] security_opt '%s' desactiva el aislamiento del contenedor o no se puede comprobar", [nombre, o])
}

capacidad_prohibida(c) if trim_prefix(upper(c), "CAP_") in capacidades_prohibidas

capacidad_prohibida(c) if contains(c, "$")

opcion_insegura(o) if contains(o, "unconfined")

opcion_insegura(o) if contains(o, "$")

# Patrón Database per Service: un servicio solo habla con su propia base "<servicio>-db".
deny contains msg if {
	some nombre, svc in input.services
	not endswith(nombre, "-db")
	some bd, _ in input.services
	endswith(bd, "-db")
	bd != sprintf("%s-db", [nombre])
	some k, v in variables(svc)
	regex.match(sprintf(`@%s[:/]`, [bd]), v)
	msg := sprintf("[%s] la variable %s apunta a la base '%s' de otro servicio (Database per Service)", [nombre, k, bd])
}

# Y tampoco puede llegar a ella por la red: cada base comparte red solo con su servicio. Las
# credenciales distintas no bastan (un servicio comprometido podría atacar la base de otro).
deny contains msg if {
	some bd, base in input.services
	endswith(bd, "-db")
	some otro, svc in input.services
	otro != bd
	otro != trim_suffix(bd, "-db")
	con_datos_propios(otro)
	some red in redes(base) & redes(svc)
	msg := sprintf("[%s] comparte la red '%s' con la base '%s' de otro servicio; cada base va en una red solo con su servicio (Database per Service)", [otro, red, bd])
}

# Sin root: un proceso que escapa del contenedor con UID 0 es root en el host. El Compose no ve el
# USER de la imagen, así que el usuario se declara en cada servicio.
deny contains msg if {
	some nombre, svc in input.services
	not "user" in object.keys(svc)
	msg := sprintf("[%s] sin 'user': no consta que corra sin root; declara un usuario sin privilegios", [nombre])
}

deny contains msg if {
	some nombre, svc in input.services
	"user" in object.keys(svc)
	not uid_sin_root(svc.user)
	msg := sprintf("[%s] user '%v' es root o no se puede comprobar", [nombre, svc.user])
}

deny contains msg if {
	some nombre, svc in input.services
	some gancho in ganchos(svc)
	gancho_inseguro(gancho)
	msg := sprintf("[%s] un gancho (post_start, pre_stop o develop.watch) corre como root o con privilegios", [nombre])
}

# Conftest solo lee este archivo: lo que llegue de otro no se revisa.
deny contains msg if {
	"include" in object.keys(input)
	msg := "'include' trae servicios de otro archivo que esta política no revisa"
}

deny contains msg if {
	some nombre, svc in input.services
	"extends" in object.keys(svc)
	msg := sprintf("[%s] 'extends' trae configuración de otro archivo que esta política no revisa", [nombre])
}

# Solo lectura: lo que deba escribirse va en un volumen o en un tmpfs.
deny contains msg if {
	some nombre, svc in input.services
	not solo_lectura(svc)
	not excepcion_de_escritura(svc)
	msg := sprintf("[%s] sin 'read_only: true': un atacante podría escribir en el contenedor; usa tmpfs o volúmenes para lo que deba cambiar", [nombre])
}

solo_lectura(svc) if svc.read_only == true

# ---------- Avisos (no bloquean) ----------

warn contains msg if {
	some nombre, svc in input.services
	not solo_lectura(svc)
	motivo := excepcion_de_escritura(svc)
	msg := sprintf("[%s] escribe en su sistema de archivos (excepción: %s)", [nombre, motivo])
}

warn contains msg if {
	some nombre, svc in input.services
	not svc.healthcheck
	msg := sprintf("[%s] sin healthcheck: Compose no sabe cuándo el servicio está listo", [nombre])
}

warn contains msg if {
	some nombre, svc in input.services
	not "no-new-privileges:true" in {x | some x in svc.security_opt}
	msg := sprintf("[%s] sin 'no-new-privileges:true' en security_opt", [nombre])
}

warn contains msg if {
	some nombre, svc in input.services
	svc.image
	not contains(svc.image, "@sha256:")
	msg := sprintf("[%s] imagen sin digest sha256: la etiqueta puede cambiar de contenido", [nombre])
}

# La base de un servicio del Compose, en una red con salida (no "internal: true").
warn contains msg if {
	some bd, base in input.services
	endswith(bd, "-db")
	trim_suffix(bd, "-db") in object.keys(input.services)
	some red in redes(base)
	not red_interna(red)
	msg := sprintf("[%s] la red '%s' no es interna (internal: true): la base podría salir a Internet", [bd, red])
}

warn contains msg if {
	some nombre, svc in input.services
	contains(svc.image, "keycloak")
	contains(sprintf("%v", [svc.command]), "start-dev")
	msg := sprintf("[%s] Keycloak en modo start-dev: solo para desarrollo local", [nombre])
}
