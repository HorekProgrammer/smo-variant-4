import argparse
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, stdev
from typing import Optional

if __package__ == "src.mode":
    from ..step_by_step.model import DEFAULT_SOURCE_INTERVALS, Model
else:
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from step_by_step.model import DEFAULT_SOURCE_INTERVALS, Model

from common.statistics import TimeSample


PARAMETERS = {
    "capacity": ("Ёмкость буфера K", (1, 3, 5, 8)),
    "devices": ("Число приборов M", (1, 2, 3, 4)),
    "load": ("Масштаб интенсивности поступления c", (0.5, 1, 1.5, 2)),
}


@dataclass
class Group:
    generated: int
    rejected: int
    waiting: TimeSample
    service: TimeSample
    stay: TimeSample
    rejected_waiting: TimeSample

    @property
    def rejection(self) -> Optional[float]:
        return self.rejected / self.generated if self.generated else None


@dataclass
class Point:
    value: float
    groups: list
    utilization: list


def pool_samples(samples) -> TimeSample:
    return TimeSample(
        sum(sample.count for sample in samples),
        math.fsum(sample.total for sample in samples),
        math.fsum(sample.squares for sample in samples),
    )


def summarize(models, source_index=None) -> Group:
    indices = range(len(DEFAULT_SOURCE_INTERVALS)) if source_index is None else [source_index]
    stats = [model.source_statistics[index] for model in models for index in indices]
    return Group(
        sum(model.sources[index].generated_count for model in models for index in indices),
        sum(item.rejected for item in stats),
        pool_samples([item.waiting for item in stats]),
        pool_samples([item.service for item in stats]),
        pool_samples([item.stay for item in stats]),
        pool_samples([item.rejected_waiting for item in stats]),
    )


def refusal_interval(models, critical_value):
    if any(not model.total_generated for model in models):
        return None
    ratios = [model.rejection_probability for model in models]
    return mean(ratios), critical_value * stdev(ratios) / math.sqrt(len(ratios))


def has_target_precision(interval) -> bool:
    return interval is not None and interval[0] > 0 and interval[1] <= 0.1 * interval[0]


def fmt(value: Optional[float]) -> str:
    return "—" if value is None else f"{value:.4f}"


def run_point(args, value, seed_generator, critical_value) -> Point:
    capacity = int(value) if args.sweep == "capacity" else args.capacity
    devices = int(value) if args.sweep == "devices" else args.devices
    load = value if args.sweep == "load" else args.load
    sources = [(a / load, b / load) for a, b in DEFAULT_SOURCE_INTERVALS]

    def run_series(horizon):
        models = []
        for _ in range(args.runs):
            model = Model(capacity, sources, [args.mu] * devices,
                          seed=seed_generator.getrandbits(64), trace=False)
            model.run_until(horizon)
            models.append(model)
        return models

    print(f"\nK={capacity} | M={devices} | c={load:g} | μ={args.mu:g}")
    horizon = args.horizon
    if args.max_horizon > horizon:
        while True:
            pilot = refusal_interval(run_series(horizon), critical_value)
            print(f"Пробная серия H={horizon:g}: "
                  f"Pотк={fmt(pilot[0]) if pilot else '—'}, "
                  f"полуширина ДИ={fmt(pilot[1]) if pilot else '—'}")
            if has_target_precision(pilot) or horizon >= args.max_horizon:
                break
            horizon = min(horizon * 2, args.max_horizon)

    models = run_series(horizon)
    groups = [summarize(models)] + [summarize(models, index) for index in range(len(sources))]
    devices_by_id = list(zip(*(model.devices for model in models)))
    busy_times = [math.fsum(device.busy_time_at(horizon) for device in group)
                  for group in devices_by_id]
    utilization = [busy_time / (horizon * args.runs) for busy_time in busy_times]
    waiting = sum(model.buffer.occupied_count for model in models)
    processing = sum(not device.is_free for model in models for device in model.devices)
    overall = groups[0]

    print(f"H={horizon:g} | прогонов={args.runs} | событий={overall.generated + overall.stay.count}")
    print(f"Незавершённые заявки: в буферах {waiting}, на приборах {processing}")
    print("Источник | Создано | Обслужено | Отказано | Pотк | Tож | Tобсл | "
          "Tпреб | Dож | Dобсл | Tож.отк")
    for label, group in zip(["Все"] + [f"И{i + 1}" for i in range(len(sources))], groups):
        print(f"{label} | {group.generated} | {group.stay.count} | {group.rejected} | "
              f"{fmt(group.rejection)} | {fmt(group.waiting.mean)} | {fmt(group.service.mean)} | "
              f"{fmt(group.stay.mean)} | {fmt(group.waiting.variance)} | "
              f"{fmt(group.service.variance)} | {fmt(group.rejected_waiting.mean)}")
    print("Прибор | Обслужено | Загрузка | Суммарное время занятости")
    for i, group in enumerate(devices_by_id):
        print(f"П{i + 1} | {sum(device.completed_count for device in group)} | "
              f"{utilization[i]:.4f} | {busy_times[i]:.4f}")
    print(f"Средняя загрузка приборов: {mean(utilization):.4f}")

    interval = refusal_interval(models, critical_value)
    if interval is None or interval[0] == 0:
        print("Относительная точность Pотк не оценивается: отказов или заявок недостаточно.")
    else:
        estimate, half_width = interval
        print(f"Pотк по повторам: {estimate:.4f} | "
              f"90%-й ДИ [{max(0, estimate - half_width):.4f}; "
              f"{min(1, estimate + half_width):.4f}] | "
              f"относительная полуширина {half_width / estimate:.1%}")
        print("Целевая точность 10% " + ("достигнута." if has_target_precision(interval)
                                          else "не достигнута."))
    return Point(value, groups, utilization)


def save_charts(points, parameter_label, output, figure_type):
    figure = figure_type(figsize=(13, 8), layout="constrained")
    figure.suptitle("Вариант 4 · Автоматический режим ОР2")
    axes = figure.subplots(2, 3).flat
    x = [point.value for point in points]
    metrics = [
        ("Доля отказов", lambda group: group.rejection),
        ("Среднее ожидание", lambda group: group.waiting.mean),
        ("Среднее обслуживание", lambda group: group.service.mean),
        ("Среднее пребывание", lambda group: group.stay.mean),
    ]
    for (title, metric), axis in zip(metrics, axes):
        axis.set_title(title)
        for i in range(len(points[0].groups)):
            axis.plot(x, [metric(point.groups[i]) for point in points], marker="o",
                      label=f"И{i}" if i else "Все")
        axis.legend()
        if title == "Доля отказов":
            axis.set_ylim(0, 1)

    axis = next(axes)
    axis.set_title("Загрузка приборов")
    axis.plot(x, [mean(point.utilization) for point in points], marker="o", label="Средняя")
    for i in range(max(len(point.utilization) for point in points)):
        axis.plot(x, [point.utilization[i] if i < len(point.utilization) else None
                      for point in points], marker="o", label=f"П{i + 1}")
    axis.set_ylim(0, 1)
    axis.legend()
    next(axes).set_visible(False)
    for axis in figure.axes[:-1]:
        axis.set_xlabel(parameter_label)
        axis.set_xticks(x, [f"{value:g}" for value in x])
        axis.grid(alpha=0.25)

    output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output)


def positive_number(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("ожидается конечное положительное число")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="СМО, вариант 4 — автоматический режим ОР2")
    parser.add_argument("--sweep", choices=PARAMETERS, default="capacity",
                        help="параметр исследования")
    parser.add_argument("--values", type=positive_number, nargs="+",
                        help="значения изменяемого параметра")
    parser.add_argument("--capacity", type=int, default=3, help="фиксированная ёмкость буфера")
    parser.add_argument("--devices", type=int, default=2, help="фиксированное число приборов")
    parser.add_argument("--load", type=positive_number, default=1.0, help="фиксированный масштаб c")
    parser.add_argument("--mu", type=positive_number, default=0.5, help="интенсивность обслуживания")
    parser.add_argument("--horizon", type=positive_number, default=1000, help="горизонт одного прогона")
    parser.add_argument("--max-horizon", type=positive_number,
                        help="верхняя граница подбора горизонта по пробным сериям")
    parser.add_argument("--runs", type=int, default=10, help="число независимых прогонов в серии")
    parser.add_argument("--seed", type=int, default=4, help="начальный seed")
    parser.add_argument("--output", type=Path, default=Path("results/variant4.svg"),
                        help="путь для графиков SVG или PNG")
    args = parser.parse_args()
    if args.capacity < 1 or args.devices < 1 or args.runs < 2:
        parser.error("нужны как минимум одно место в буфере, один прибор и два прогона")
    args.max_horizon = args.horizon if args.max_horizon is None else args.max_horizon
    if args.max_horizon < args.horizon:
        parser.error("--max-horizon должен быть не меньше --horizon")
    if args.output.suffix.lower() not in {".svg", ".png"}:
        parser.error("--output должен иметь расширение .svg или .png")
    label, defaults = PARAMETERS[args.sweep]
    values = sorted(set(args.values or defaults))
    if args.sweep != "load" and any(value != int(value) for value in values):
        parser.error("для буфера и числа приборов нужны целые значения")

    try:
        from matplotlib.figure import Figure
        from scipy.stats import t
    except ImportError as exc:
        parser.exit(1, f"{exc}. Установите зависимости: python -m pip install -r src/mode/requirements.txt\n")

    print(f"АВТОМАТИЧЕСКИЙ РЕЖИМ ОР2 | Вариант 4 | seed={args.seed}")
    seeds = random.Random(args.seed)
    critical_value = t.ppf(0.95, args.runs - 1)
    points = [run_point(args, value, seeds, critical_value) for value in values]
    save_charts(points, label, args.output, Figure)
    print(f"\nГрафики ОР2 сохранены в {args.output}")


if __name__ == "__main__":
    main()
