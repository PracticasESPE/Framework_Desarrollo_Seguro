import type { RmqOptions } from '@nestjs/microservices';
import { plainToInstance } from 'class-transformer';
import { IsIn, IsISO8601, IsUUID, Matches, validateSync } from 'class-validator';

/**
 * Event bus del sistema (fase 7): un exchange de RabbitMQ de tipo topic que comparten todos los
 * servicios. El productor publica sin saber quién escucha; cada consumidor enlaza su cola con
 * «<productor>.#» por cada servicio del que depende de forma asíncrona en la arquitectura.
 */
export const EXCHANGE_EVENTOS = 'eventos';

export const ACCIONES = ['creado', 'actualizado', 'eliminado'] as const;

export type Accion = (typeof ACCIONES)[number];

/**
 * Lo que viaja en cada evento. Solo identificadores, nunca los datos del registro: quien necesite
 * más los pide por la API, con su token (un evento no debe filtrar datos a quien no puede leerlos).
 */
export class EventoDominio {
  @IsUUID()
  id!: string;

  @Matches(/^[a-z][a-z0-9_]{1,39}$/)
  entidad!: string;

  @IsIn(ACCIONES)
  accion!: Accion;

  @IsISO8601({ strict: true })
  ocurrido_en!: string;
}

/** «pedidos.pedido.creado»: la clave de enrutamiento y el patrón del evento. */
export function claveDeEvento(servicio: string, entidad: string, accion: Accion): string {
  return `${servicio}.${entidad}.${accion}`;
}

/**
 * Valida un mensaje recibido. Llega de la red: si no es exactamente un evento (lista blanca, sin
 * propiedades de más), devuelve undefined y el consumidor lo descarta.
 */
export function leerEvento(datos: unknown): EventoDominio | undefined {
  if (typeof datos !== 'object' || datos === null || Array.isArray(datos)) return undefined;
  const evento = plainToInstance(EventoDominio, datos);
  const errores = validateSync(evento, { whitelist: true, forbidNonWhitelisted: true });
  return errores.length === 0 ? evento : undefined;
}

// Opciones comunes: exchange topic durable, mensajes persistentes y comodines en los patrones.
function opcionesComunes(url: string): NonNullable<RmqOptions['options']> {
  return {
    urls: [url],
    exchange: EXCHANGE_EVENTOS,
    exchangeType: 'topic',
    wildcards: true,
    persistent: true,
  };
}

/** Quien publica: no declara cola propia, solo el exchange. */
export function opcionesProductor(url: string): NonNullable<RmqOptions['options']> {
  return opcionesComunes(url);
}

/**
 * Quien escucha: su cola durable, confirmación manual (un mensaje no se pierde si el servicio
 * cae a mitad) y como mucho 10 sin confirmar a la vez.
 */
export function opcionesConsumidor(url: string, cola: string): NonNullable<RmqOptions['options']> {
  return {
    ...opcionesComunes(url),
    queue: cola,
    queueOptions: { durable: true },
    noAck: false,
    prefetchCount: 10,
  };
}
