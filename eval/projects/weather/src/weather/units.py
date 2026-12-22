def c_to_f(celsius: float) -> float:
    return round(celsius * 9 / 5 + 32, 1)


def kmh_to_ms(kmh: float) -> float:
    return round(kmh / 3.6, 2)


def describe(temp_c: float) -> str:
    if temp_c < 0:
        return "freezing"
    if temp_c < 15:
        return "cold"
    if temp_c < 25:
        return "mild"
    return "hot"
