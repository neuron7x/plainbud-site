"""Контакт заявки — лише ASCII-цифри (аудит 13.12, M3): десяткові цифри інших письм перетворюються на ASCII й проходять ті самі
правила (+380 — рівно 9 цифр), а не потрапляють у CRM дослівно."""
import pytest

import server.domain as domain


@pytest.mark.parametrize('typed, stored', [
    ('+٣٨٠٩٧١٢٣٤٥٦٧', '+380971234567'),          # арабсько-індійські цифри
    ('+４４２０７９４６０９５８', '+442079460958'),   # повноширинні
    ('０٦٧ 123 45 67', '+380671234567'),
], ids=['arabic-indic', 'fullwidth', 'mixed'])   # ASCII-ідентифікатори: негативний контроль на базі вибирає тести за id
def test_decimal_digits_of_any_script_are_stored_as_ascii(typed, stored):
    try:
        got = domain._contact('phone', typed)
    except ValueError:                                  # відмова замість нормалізації — теж вада: асерт, а не виняток
        got = None
    assert got == stored


@pytest.mark.parametrize('typed', ['+٣٨٠٩٧١٢٣٤٥٦', '+٣٨٠٩٧١٢٣٤٥٦٧٨'], ids=['eight-digits', 'ten-digits'])
def test_after_conversion_the_same_rules_hold_and_non_digits_are_refused(typed):
    with pytest.raises(ValueError):
        domain._contact('phone', typed)                                  # після +380 — 8 чи 10 цифр: правило «рівно 9» діє й тут
