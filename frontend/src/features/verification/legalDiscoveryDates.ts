export function calendarDate(x: unknown): x is string {
  if (
    typeof x !== 'string' ||
    x.length !== 10 ||
    !/^\d{4}-\d{2}-\d{2}$/.test(x)
  )
    return false;
  const year = Number(x.slice(0, 4));
  const month = Number(x.slice(5, 7));
  const day = Number(x.slice(8, 10));
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const monthDays = [
    31,
    leap ? 29 : 28,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
  ];
  return (
    year > 0 &&
    month >= 1 &&
    month <= 12 &&
    day >= 1 &&
    day <= (monthDays[month - 1] ?? 0)
  );
}
