from app.services.numeros import verifier_numero


def test_un_seul_numero_par_champ(app):
    with app.app_context():
        assert verifier_numero("66 12 34 56")[0] == "+23566123456" and verifier_numero("66123456")[1] is None
        assert verifier_numero("")[0] == ""
        for double in ("66123456 / 99123456", "66123456;99123456", "66123456 et 99123456"):
            assert "Un seul numéro" in verifier_numero(double)[1]
        assert "pas valide" in verifier_numero("123")[1]
