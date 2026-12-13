/* Відсів мостів порівнянням моментів (Alberta Moment Comparison → ProMiles Integrated Bridge Analysis; FHWA-HOP-17-061 §8).
   Це не розрахунок моста: рейтингів і прогонів українських мостів у відкритих даних немає. Це відповідь на питання
   «чи навантажує цей автопоїзд однопрогінну балку прогоном L сильніше, ніж законний автопоїзд тієї самої геометрії?» —
   за максимальним згинальним моментом і поперечною силою від рухомого навантаження (будівельна механіка: лінії впливу
   однопрогінної балки). FHWA: перевірка такого роду — лише «червоний прапорець», безпеки моста вона не доводить.
   Одиниці: тонни (сила тяжіння як маса), метри; момент — т·м, поперечна сила — т. Детерміновано, без мережі. */

/** Позиції осей від першої, м. @param {number[]} gaps  @returns {number[]} */
export const positions = gaps => gaps.reduce((acc, g) => (acc.push(acc[acc.length - 1] + g), acc), [0]);

/** Момент у перерізі x, коли сила c стоїть у перерізі (лінія впливу моменту однопрогінної балки). */
function momentAt(loads, pos, span, c, x) {
  let m = 0;
  for (let i = 0; i < loads.length; i++) {
    const a = pos[i] - pos[c] + x;
    if (a < 0 || a > span) continue;
    m += loads[i] * (a <= x ? a * (span - x) / span : x * (span - a) / span);   // ордината лінії впливу моменту
  }
  return m;
}

/** Максимальний момент і поперечна сила від рухомих зосереджених сил на однопрогінній балці — точно, без кроку сітки.
 *  Момент: максимум завжди під однією з сил c. Для сили c у перерізі x момент — кусково-квадратична функція x; межі шматків —
 *  положення, де сила заходить на прогін чи сходить з нього. Максимум — на межі шматка або у вершині параболи.
 *  Поперечна сила біля опори: лінія впливу реакції лінійна (1 на опорі, 0 на іншій), тож максимум — коли одна з сил
 *  стоїть на опорі, а сили з іншого боку від неї вже зійшли з прогону; перебираються всі сили й обидва напрямки руху
 *  (рецензія PR 168: важка внутрішня вісь на опорі, крайня — поза прогоном).
 *  @param {number[]} loads  @param {number[]} pos  @param {number} span  @returns {{M: number, V: number}} */
export function envelope(loads, pos, span) {
  if (!(span > 0) || loads.length !== pos.length || !loads.length) throw new RangeError('прогін і осі не узгоджені');
  let M = 0, V = 0;
  for (let c = 0; c < loads.length; c++) {
    const xs = [0, span];
    for (let i = 0; i < loads.length; i++) {
      for (const b of [pos[c] - pos[i], span + pos[c] - pos[i]]) if (b > 0 && b < span) xs.push(b);
    }
    xs.sort((p, q) => p - q);
    for (let k = 0; k < xs.length; k++) {
      const m = momentAt(loads, pos, span, c, xs[k]);
      if (m > M) M = m;
      if (k + 1 === xs.length || xs[k + 1] - xs[k] <= 0) continue;
      const mid = (xs[k] + xs[k + 1]) / 2;                // шматок [xs[k]; xs[k+1]]: набір сил на прогоні сталий
      let sl = 0, dl = 0, sr = 0, er = 0;
      for (let i = 0; i < loads.length; i++) {
        const d = pos[i] - pos[c], a = d + mid;
        if (a < 0 || a > span) continue;
        if (d <= 0) { sl += loads[i]; dl += loads[i] * d; } else { sr += loads[i]; er += loads[i] * (span - d); }
      }
      const top = (sl * span - dl + er) / (2 * (sl + sr));   // вершина: span·m(x) = −(sl+sr)x² + (sl·span − dl + er)x + dl·span
      if (top > xs[k] && top < xs[k + 1]) { const v = momentAt(loads, pos, span, c, top); if (v > M) M = v; }
    }
  }
  for (let j = 0; j < loads.length; j++) {
    for (const dir of [1, -1]) {                          // поїзд їде в обидва боки
      let v = 0;
      for (let i = 0; i < loads.length; i++) { const a = dir * (pos[i] - pos[j]); if (a >= 0 && a <= span) v += loads[i] * (span - a) / span; }
      if (v > V) V = v;
    }
  }
  return { M, V };
}

/** Порівняння з еталоном на ряді прогонів. ratio > 1 хоч на одному — «гірше за законний: потрібен інженер-мостовик».
 *  @param {{loads: number[], gaps: number[]}} actual  @param {{loads: number[], gaps: number[]}} reference
 *  @param {number[]} [spans]  @returns {{rows: {span: number, m: number, v: number}[], worst: number, worse: boolean}} */
export function compare(actual, reference, spans = [5, 10, 15, 20, 25, 30, 40, 50, 60]) {
  const pa = positions(actual.gaps), pr = positions(reference.gaps);
  const rows = spans.map(L => {
    const a = envelope(actual.loads, pa, L), r = envelope(reference.loads, pr, L);
    return { span: L, m: a.M / r.M, v: a.V / r.V };
  });
  const worst = Math.max(...rows.flatMap(r => [r.m, r.v]));
  return { rows, worst: Math.round(worst * 1000) / 1000, worse: worst > 1 + 1e-9 };
}
