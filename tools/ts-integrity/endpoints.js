// Lista los endpoints HTTP de un servicio NestJS: «MÉTODO /ruta», uno por línea en JSON.
// Usa la API del compilador de TypeScript que ya trae el servicio (node_modules/typescript),
// así no hace falta instalar nada más.
// Uso: node endpoints.js <carpeta-del-servicio>
'use strict';

const path = require('node:path');
const fs = require('node:fs');

const carpeta = path.resolve(process.argv[2] || '.');
const ts = require(path.join(carpeta, 'node_modules', 'typescript'));

const METODOS = { Get: 'GET', Post: 'POST', Put: 'PUT', Patch: 'PATCH', Delete: 'DELETE' };

function archivosControlador(dir) {
  const salida = [];
  for (const entrada of fs.readdirSync(dir, { withFileTypes: true })) {
    const ruta = path.join(dir, entrada.name);
    if (entrada.isDirectory()) {
      if (entrada.name !== 'node_modules' && entrada.name !== 'dist') {
        salida.push(...archivosControlador(ruta));
      }
    } else if (entrada.name.endsWith('.controller.ts')) {
      salida.push(ruta);
    }
  }
  return salida;
}

function textoArgumento(decorador, fuente) {
  const expresion = decorador.expression;
  if (!ts.isCallExpression(expresion) || expresion.arguments.length === 0) return '';
  const argumento = expresion.arguments[0];
  if (ts.isStringLiteral(argumento) || ts.isNoSubstitutionTemplateLiteral(argumento)) {
    return argumento.text;
  }
  return argumento.getText(fuente);
}

function nombreDecorador(decorador) {
  const expresion = decorador.expression;
  const llamada = ts.isCallExpression(expresion) ? expresion.expression : expresion;
  return ts.isIdentifier(llamada) ? llamada.text : '';
}

function unir(...partes) {
  const limpias = partes.map((p) => String(p || '').replace(/^\/+|\/+$/g, '')).filter(Boolean);
  return '/' + limpias.join('/');
}

const endpoints = [];
for (const archivo of archivosControlador(carpeta)) {
  const fuente = ts.createSourceFile(archivo, fs.readFileSync(archivo, 'utf8'), ts.ScriptTarget.Latest, true);
  const visitar = (nodo) => {
    if (ts.isClassDeclaration(nodo)) {
      const decoradores = ts.canHaveDecorators(nodo) ? ts.getDecorators(nodo) || [] : [];
      const control = decoradores.find((d) => nombreDecorador(d) === 'Controller');
      if (control) {
        const prefijo = textoArgumento(control, fuente);
        for (const miembro of nodo.members) {
          if (!ts.isMethodDeclaration(miembro)) continue;
          const decoradoresMetodo = ts.canHaveDecorators(miembro) ? ts.getDecorators(miembro) || [] : [];
          for (const d of decoradoresMetodo) {
            const metodo = METODOS[nombreDecorador(d)];
            if (metodo) endpoints.push(`${metodo} ${unir(prefijo, textoArgumento(d, fuente))}`);
          }
        }
      }
    }
    ts.forEachChild(nodo, visitar);
  };
  visitar(fuente);
}

process.stdout.write(JSON.stringify([...new Set(endpoints)].sort()));
