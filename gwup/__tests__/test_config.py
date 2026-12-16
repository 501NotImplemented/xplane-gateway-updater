from gwup import config


def test_readable_name_folds_diacritics_and_punctuation():
    assert config.readable_name("Vadul lui Vodă") == "Vadul_lui_Voda"
    assert config.readable_name("Kyiv (Zhuliany) Int'l") == "Kyiv_Zhuliany_Int_l"


def test_readable_name_is_limited_without_trailing_underscore():
    assert config.readable_name("Aaaa Bbbb", limit=5) == "Aaaa"


def test_package_name_adds_the_airport_name(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "airport_dir", lambda icao: tmp_path / icao.upper())
    work = tmp_path / "XLU0003" / "work"
    work.mkdir(parents=True)
    (work / "XLU0003.dat").write_text("I\n1200 x\n\n1 535 0 0 XLU0003 Vadul lui Voda\n", encoding="utf-8")
    assert config.package_name("xlu0003") == "GWUP_XLU0003_Vadul_lui_Voda"


def test_package_name_without_apt_dat_is_the_bare_id(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "airport_dir", lambda icao: tmp_path / icao.upper())
    assert config.package_name("XLU0003") == "GWUP_XLU0003"
