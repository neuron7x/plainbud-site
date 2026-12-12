/* Час руху й зона досяжності автопоїзда з тралом — чисті функції без DOM (docs/geo/SPEC.md, «Модель часу автопоїзда»).
   Модель: стала середня швидкість руху v, яку задає логіст; типово 40 км/год — число власника для трала з технікою.
   Час = довжина маршруту автопоїзда ÷ v, без зупинок; зона за час T — усе, куди дорогами не далі v·T.
   Рушій рахує час за дозволеною швидкістю доріг: для навантаженого трала це завищена швидкість і занижений час. */
export const SPEED = Object.freeze({ min: 10, max: 90, typical: 40 });

/** Швидкість у межах моделі: число поза межами зводиться до найближчої межі (час не росте зі швидкістю — монотонно),
 *  не число — типова.  @param {unknown} kmh  @returns {number} */
export const speed = kmh => typeof kmh === 'number' && Number.isFinite(kmh) ? Math.min(SPEED.max, Math.max(SPEED.min, kmh)) : SPEED.typical;

/** Поле швидкості: порожнє — типова; десяткове число в межах — воно саме; решта — null (розрахунок зупиняють,
 *  а не рахують за іншою швидкістю, ніж введено).  @param {unknown} text  @returns {number | null} */
export function readSpeed(text) {
  const s = String(text ?? '').trim().replace(',', '.');
  if (s === '') return SPEED.typical;
  const v = /^\d+(?:\.\d+)?$/.test(s) ? Number(s) : NaN;
  return v >= SPEED.min && v <= SPEED.max ? v : null;
}

/** Хвилини в дорозі, округлені вгору: план не обіцяє прибуття раніше, ніж воно можливе.
 *  @param {unknown} km  довжина маршруту  @param {unknown} kmh  середня швидкість руху
 *  @returns {number | null}  null — довжина не є невід'ємним скінченним числом */
export function minutes(km, kmh) {
  if (typeof km !== 'number' || !Number.isFinite(km) || km < 0) return null;
  return Math.max(0, Math.ceil(km / speed(kmh) * 60 - 1e-9));               // −1e-9: 40 км ÷ 40 км/год — рівно 60 хв, не 61
}

/** Радіус зони досяжності дорогами, км (до десятих): v·T.
 *  @param {number} min  час, хв  @param {unknown} kmh  середня швидкість руху  @returns {number} */
export const reachKm = (min, kmh) => Math.round(speed(kmh) * min / 6) / 10;
