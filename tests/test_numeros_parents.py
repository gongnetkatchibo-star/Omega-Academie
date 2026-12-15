from app.services.numeros import verifier_numero


def test_un_seul_numero_par_champ(app):
    with app.app_context():
        assert verifier_numero("66 12 34 56")[0] == "+23566123456" and verifier_numero("66123456")[1] is None
        assert verifier_numero("")[0] == ""
        for double in ("66123456 / 99123456", "66123456;99123456", "66123456 et 99123456"):
            assert "Un seul numéro" in verifier_numero(double)[1]
        assert "pas valide" in verifier_numero("123")[1]


def test_dossiers_existants_separes_au_demarrage(app, db, creer_classe, creer_eleve):
    """Numéros saisis avant le contrôle : « A / B » est séparé, le second
    va dans « Autre numéro » s'il est vide ; sinon rien n'est perdu."""
    from app.services.numeros import corriger_numeros_existants

    cp = creer_classe("CP1")
    a = creer_eleve("Awa A", cp)
    a.telephone_parent = "66 12 34 56 / 99 12 34 56"
    b = creer_eleve("Bobo B", cp)
    b.telephone_parent, b.telephone_urgence = "66111111/99111111", "+23590000000"
    db.session.commit()
    corriger_numeros_existants(app)
    db.session.expire_all()
    assert (a.telephone_parent, a.telephone_urgence) == ("+23566123456", "+23599123456")
    assert (b.telephone_parent, b.telephone_urgence) == ("66111111/99111111", "+23590000000")


def test_import_excel_deux_numeros_dans_une_case():
    from app.services.numeros import separer_numeros

    assert separer_numeros("66123456 / 99123456") == ["66123456", "99123456"]
    assert separer_numeros("66123456 et 99123456") == ["66123456", "99123456"]
    assert separer_numeros("66123456") == ["66123456"]
    assert separer_numeros("") == []
