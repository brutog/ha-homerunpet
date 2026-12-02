# homerunPET for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![Validate](https://github.com/brutog/ha-homerunpet/actions/workflows/validate.yml/badge.svg)](https://github.com/brutog/ha-homerunpet/actions/workflows/validate.yml)

Unofficial Home Assistant integration for **homerunPET (霍曼宠物) self-cleaning litter boxes**
that use the EZVIZ Wi-Fi module, tested with the **CS106** on Chinese and US accounts.
It talks to the vendor cloud the same way the phone app does. There is no local API on these boxes.

This is a fork of [folkerist/ha-homerunpet](https://github.com/folkerist/ha-homerunpet) that adds
an account login which renews itself, and the international app's constants for accounts outside
China.

> **Not affiliated with, endorsed by or supported by Shenzhen Qianhai Homerun Smart Technology Co., Ltd.**
> It uses an undocumented API that can change or disappear at any time. Using it may break the
> app's terms of service; use it at your own risk.
>
> homerunPET, 霍曼宠物 and the homerunPET logo are trademarks of their owner. They are used here
> only to identify the devices this integration works with; the logo in
> `custom_components/homerun/brand/` is not covered by this project's MIT license.

[Русский — ниже](#по-русски)

## Features

| Entity | What it does |
|---|---|
| Number **Cleaning delay after the cat leaves** (1–60 min) | `AutoShovel.time` |
| Switches **Auto clean**, **Night mode**, **Auto litter refill**, **Auto cover**, **Kitten protection**, **Child lock** | box settings |
| Buttons **Clean now**, **Add litter** | the actions the app offers for these boxes |
| Sensors: activity, visits today, last visit, cat weight, visit duration, cleanings today, last cleaning, faults, firmware | |
| Binary sensors: online, waste bin full, litter reservoir low, drum litter low, problem | |
| Event **Cat visit** (time, weight, duration) | fired once per new visit, for automations |

Settings made of several fields (auto clean + delay, night mode + its window) are written
read-modify-write: the integration reads the current value from the box first and changes only
one field. If the read fails, nothing is written.

Polling: status, activity, containers, visits, cleanings and faults every minute
(about 7 requests per box); settings and firmware every 10 minutes and after each change.

## Login

Two ways to connect, chosen when adding the integration:

**Log in with email or phone (recommended).** Pick the country you chose when signing up in the
app (it decides which cloud the account lives in), then the email or phone number and password.
When the cloud drops the session, the integration logs in again by itself, so there is nothing to
renew by hand. Only the app's password hash (`MD5Pwd`, the value the app itself sends) is stored,
not the password. If the password changes, Home Assistant asks for the new one.

The cloud keeps **one session per account**, so this logs the phone app out (code `4001`), and
signing the app back in logs Home Assistant out. Home Assistant then logs in again, at most once
every 5 minutes, so the two do not keep kicking each other out. If you want to keep using the
app, create a second account and share the litter box with it in the app, then use that account here.

**Paste the app's token.** Reuses the session the app already has, so the phone stays logged in,
but the token has to be pasted again whenever the cloud drops it. No root needed (the app writes
its requests to the Android log):

1. Enable USB debugging on the phone, connect it to a computer with `adb`.
2. Open the homerunPET / 霍曼宠物 app and open the litter box page.
3. Run:
   ```sh
   adb logcat -d | grep -m1 -oE 'x-token: [^ ]+' | cut -d' ' -f2
   ```

Keep the token private: it gives full access to the account.

## Installation

HACS → ⋮ → **Custom repositories** → `https://github.com/brutog/ha-homerunpet`, type
**Integration** → install **homerunPET** → restart Home Assistant →
**Settings → Devices & services → Add integration → homerunPET** → log in, or paste the token and
pick the region (China for 霍曼宠物 accounts).

Manual: copy `custom_components/homerun` into `<config>/custom_components/` and restart.

## Supported devices

Tested: **CS106** (EZVIZ module) on the Chinese cloud `api.homerunsmart.com` (model code
`C5F40390`) and on the US cloud `usapi.homerunsmart.com` (the box reports model `B9012801`).
Other homerunPET litter boxes with the EZVIZ module (`C627DB69`, `C9EF47BB`, `C58BEDC0`, …) use the
same API and should work; the newer self-developed boxes (`A90152xx`, `B90152xx`, `A9012803`) use a
different API and are **not** supported yet. Other regions (EU, …) are selectable but untested.

Not exposed on purpose: open/reset the entrance, factory reset, reboot, and actions the CS106
rejects (`ManualLayingCatLitter`) or that need a camera module (`ManualAirClean`).

## How it works

- `POST https://<region>api.homerunsmart.com/app/v1/...`, body `{"data": {...}, "timestamp": "<unix>", "sign": "<hex>"}`;
  `sign = sha256("k=v&" for data keys sorted descending + "appKey=<app secret>&timestamp=<ts>")`.
  Header `x-token` carries the token, `X-Application-Id` says which app build signed it. The
  Chinese and the international app each have their own app id and secret.
- The login screen's country list (`GET https://app.homerunsmartapi.com/v1/common/countries`,
  HMAC-signed) gives each country's API host and the `countryCode`/`region` its login sends.
- Box properties and actions go through `POST /app/v1/devices/control`, which the cloud relays to
  the EZVIZ "otap" property/action API (`AutoShovel`, `LitterMargin`, `MachineTask`, `NightMode`,
  `ManualShovel`, `AutomaticSand`, …).
- The client (`custom_components/homerun/api/`) does not depend on Home Assistant and is tested
  against sanitised recorded cloud answers in `tests/`.

```sh
pip install aiohttp pytest pytest-asyncio && python -m pytest -q tests
```

---

## По-русски

Неофициальная интеграция для самоочищающихся лотков homerunPET (霍曼宠物) с модулем EZVIZ,
проверена на **CS106** с китайским аккаунтом. Работает через облако производителя, как приложение;
локального управления у этих лотков нет. С производителем никак не связана, API недокументирован
и может измениться; использование может нарушать пользовательское соглашение приложения.
Название homerunPET и логотип принадлежат их владельцу и используются только чтобы обозначить
совместимые устройства; на логотип лицензия MIT не распространяется.

**Вход.** Два способа. Рекомендуемый — войти по почте или телефону и паролю, выбрав страну из
регистрации: когда облако сбросит сессию, интеграция войдёт снова сама; хранится только хеш пароля,
который отправляет приложение. Облако держит одну сессию на аккаунт, поэтому такой вход выкидывает
приложение на телефоне (повторный вход — не чаще раза в 5 минут). Чтобы пользоваться и приложением,
заведите второй аккаунт и поделитесь с ним лотком. Второй способ — вставить токен приложения:
откройте приложение, подключите телефон с отладкой по USB и выполните
`adb logcat -d | grep -m1 -oE 'x-token: [^ ]+' | cut -d' ' -f2` (root не нужен); телефон остаётся
в аккаунте, но токен придётся вставлять заново, когда облако его сбросит.

**Установка.** HACS → ⋮ → «Пользовательские репозитории» → `https://github.com/brutog/ha-homerunpet`,
тип «Интеграция» → установить → перезапустить HA → «Настройки → Устройства и службы → Добавить
интеграцию → homerunPET» → войти или вставить токен (регион «Китай» для аккаунтов 霍曼宠物).

**Что есть:** задержка уборки после ухода кошки (1–60 мин), автоуборка, ночной режим, автодосыпание,
автоприкапывание, защита котят и от детей; кнопки «Убрать сейчас» и «Досыпать наполнитель»; визиты,
вес кошки, уборки, ёмкости, ошибки, «в сети», прошивка; событие «Визит кошки» для автоматизаций.

## License

Code: MIT (see `LICENSE`). The homerunPET name and logo belong to their owner and are not licensed by this project (see `NOTICE`).
