from app.modules.quote_engine.web_contact import contact_from_conversation

CONV = [
    {"role": "assistant", "content": "¿me pasás tu nombre, WhatsApp y email? soporte@dangelo.com 0341 4000000"},
    {"role": "user", "content": "Mi nombre es arq. Maria Victoria Gasapary, mi whastapp es +54 341 5 617 808 y mi mail es ArqGaspary@gmail.com"},
    {"role": "user", "content": "mesada de 2,40 x 0,60 en Rosario"},
]


def test_lee_telefono_y_email_del_cliente():
    phone, email = contact_from_conversation(CONV)
    assert phone == "+54 341 5 617 808"
    assert email == "arqgaspary@gmail.com"


def test_ignora_lo_que_dice_el_bot_y_las_medidas():
    assert contact_from_conversation(CONV[:1]) == (None, None)
    assert contact_from_conversation(CONV[2:]) == (None, None)


def test_sin_conversacion():
    assert contact_from_conversation(None) == (None, None)
    assert contact_from_conversation([{"role": "user", "content": 5}, "x"]) == (None, None)
