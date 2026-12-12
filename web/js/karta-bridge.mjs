/* Відсів мостів порівнянням моментів (Alberta Moment Comparison → ProMiles Integrated Bridge Analysis; FHWA-HOP-17-061 §8).
   Це не розрахунок моста: рейтингів і прогонів українських мостів у відкритих даних немає. Це відповідь на питання
   «чи навантажує цей автопоїзд однопрогінну балку прогоном L сильніше, ніж законний автопоїзд тієї самої геометрії?» —
   за максимальним згинальним моментом і поперечною силою від рухомого навантаження (будівельна механіка: лінії впливу
   однопрогінної балки). FHWA: перевірка такого роду — лише «червоний прапорець», безпеки моста вона не доводить.
   Одиниці: тонни (сила тяжіння як маса), метри; момент — т·м, поперечна сила — т. Детерміновано, без мережі. */

/** Позиції осей від першої, м. @param {number[]} gaps  @returns {number[]} */
export const positions = gaps => gaps.reduce((acc, g) => (acc.push(acc[acc.length - 1] + g), acc), [0]);

/** Максимальний момент і поперечна сила від рухомих зосереджених сил на однопрогінній балці.
 *  Точний пошук: максимум моменту завжди під однією з сил; для кожної сили-кандидата перебираються положення
 *  поїзда, де ця сила стоїть у перерізі, і переріз проходить прогін з кроком step. Поперечна сила — сила на опорі.
 *  @param {number[]} loads  @param {number[]} pos  @param {number} span  @param {number} [step]
 *  @returns {{M: number, V: number}} */
export function envelope(loads, pos, span, step = 0.01) {
  if (!(span > 0) || loads.length !== pos.length || !loads.length) throw new RangeError('прогін і осі не узгоджені');
  let M = 0, V = 0;
  const n = Math.max(1, Math.round(span / step));
  for (let k = 0; k <= n; k++) {
    const x = span * k / n;                                // переріз
    for (let c = 0; c < loads.length; c++) {
      const shift = x - pos[c];                            // поїзд зсунуто так, що сила c у перерізі x
      let m = 0;
      for (let i = 0; i < loads.length; i++) {
        const a = pos[i] + shift;
        if (a < 0 || a > span) continue;
        m += loads[i] * (a <= x ? a * (span - x) / span : x * (span - a) / span);   // ордината лінії впливу моменту
      }
      if (m > M) M = m;
    }
    for (const dir of [1, -1]) {                          // поперечна сила біля опори; поїзд їде в обидва боки
      const first = dir > 0 ? pos[0] : pos[pos.length - 1];
      let v = 0;
      for (let i = 0; i < loads.length; i++) { const a = dir * (pos[i] - first) + x; if (a >= 0 && a <= span) v += loads[i] * (span - a) / span; }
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
