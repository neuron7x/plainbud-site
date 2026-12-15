"""Передпольотний гейт (tools/preflight.py): виявлення перейменованих/прибраних тестів для прив'язаних реєстрів
(модель загроз, храповик JUnit). Саме цей клас дрейфу коштував 15.12 трьох циклів CI по ~20 хв."""
import tools.preflight as pf


def test_detects_renamed_and_removed_test_functions():
    base = 'def test_old():\n    pass\n\n\nclass TestX:\n    def test_m(self):\n        pass\n'
    head = 'def test_new():\n    pass\n\n\nclass TestX:\n    def test_m(self):\n        pass\n'
    assert pf.test_funcs(base) == {'test_old', 'test_m'}
    assert pf.test_funcs(base) - pf.test_funcs(head) == {'test_old'}        # перейменування помічено
    assert pf.test_funcs(head) - pf.test_funcs(base) == {'test_new'}
    assert 'test_m' in pf.test_funcs(head)                                   # метод класу Test* теж


def test_syntax_error_source_yields_no_funcs_not_a_crash():
    assert pf.test_funcs('def broken(:\n') == set()                          # зламаний файл не валить гейт
    assert pf.test_funcs('') == set() and pf.test_funcs(None) == set()
