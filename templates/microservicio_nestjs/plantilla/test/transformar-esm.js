// Jest ejecuta las pruebas como CommonJS y, antes de Node 24.9, no sabe cargar un paquete
// publicado solo como módulo ES. amqp-connection-manager (el transporte de RabbitMQ de NestJS)
// depende de uno: promise-breaker. Aquí se traduce a CommonJS con el TypeScript del servicio,
// solo para las pruebas: en producción Node lo carga tal cual.
const ts = require('typescript');

module.exports = {
  process(codigo, ruta) {
    const { outputText } = ts.transpileModule(codigo, {
      fileName: ruta,
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2023 },
    });
    return { code: outputText };
  },
};
