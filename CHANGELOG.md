# Integrated edition

## Що змінилось у рушії

- Виправлено `Range` у `rolling/session_source.js` (регулярка шукала буквальне `\d` замість цифр, тому keep і перемотка отримували 416).
- `keep` більше не потребує подвійного місця: кільце шматків обмежене, файл копіюється один раз.
- Серії в паках: розпізнає `S01E02`, `1x02`, `Season 2/03.mkv`, `Сезон 1/Серія 05`; неоднозначні паки так само просять вибрати файл.
- Зовнішня озвучка зсувається там, де стартує доріжка (`-ss` + `adelay`, AAC), а не `-itsoffset` при copy. Автооцінка зсуву без numpy (`app_core/audio_sync.py`), ручний nudge зберігається в SQLite.
- `preflight.py`: ffprobe по заголовку: DV5, бітрейт > 36 Мбіт/с, доріжки аудіо/субтитрів, що потребує перекодування звуку.
- Одна ідентичність фільму (`identity.py`, SQLite v2): історія і «Продовжити» працюють і для P2P без сторінки каталогу.


The phone UI, session manager, local search and compatibility evidence are included together. Media files and private runtime settings are excluded.
