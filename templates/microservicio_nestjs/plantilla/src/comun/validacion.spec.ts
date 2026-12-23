import { IsNumber, validate } from 'class-validator';

import { MaximoDecimales } from './validacion';

class Importe {
  @IsNumber({ allowNaN: false, allowInfinity: false })
  @MaximoDecimales(2)
  valor!: number;
}

const erroresDe = (valor: unknown) =>
  validate(Object.assign(new Importe(), { valor }));

describe('MaximoDecimales', () => {
  it.each([0, 1, 1.5, 12.34, 99999999.99])('acepta %p', async (valor) => {
    expect(await erroresDe(valor)).toHaveLength(0);
  });

  it.each([0.001, 1.005, 0.1 + 0.2])(
    'rechaza más decimales de los permitidos: %p',
    async (valor) => {
      expect(await erroresDe(valor)).toHaveLength(1);
    },
  );

  // @IsNumber({ maxDecimalPlaces }) de class-validator lanza un TypeError con estos valores y
  // el servicio respondía 500 (lo encontró Schemathesis). Aquí debe rechazarlos sin lanzar nada.
  it.each([1e-10, 5e-324, -1e-323, 1.5e-7])(
    'rechaza la notación exponencial sin lanzar un error: %p',
    async (valor) => {
      await expect(erroresDe(valor)).resolves.toHaveLength(1);
    },
  );

  it.each(['1.5', null, undefined, {}, []])(
    'rechaza lo que no es un número: %p',
    async (valor) => {
      expect((await erroresDe(valor)).length).toBeGreaterThan(0);
    },
  );
});
