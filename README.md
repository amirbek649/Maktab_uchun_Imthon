# BSB — Elektron baholash platformasi

O‘quvchilardan bo‘lim bo‘yicha summativ baholash (BSB) testlarini olish va o‘qituvchi panelida natijalarni boshqarish uchun veb-platforma.

## Ishga tushirish

```powershell
python run.py
```

Server ishga tushgach brauzerda quyidagi manzilni oching:
- http://127.0.0.1:8000

## Standart o‘qituvchi kirish ma'lumotlari

- **Login:** `teacher`
- **Parol:** `bsb2026`

Kirgandan so‘ng o‘qituvchi panelidan (**Parol** tugmasi orqali) parolni o‘zgartirishingiz yoki `.env` faylida `BSB_TEACHER_USERNAME` va `BSB_TEACHER_PASSWORD` qiymatlarini belgilashingiz mumkin.

## Testlarni ishga tushirish

```powershell
python -m pytest -v tests/test_bsb.py
```
