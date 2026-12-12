# М. Эстетика — Нативное iOS-приложение (Xcode + Taptic Engine)

Нативная iOS-оболочка (`Swift 5`, `WKWebView`, `CoreHaptics`, `UIImpactFeedbackGenerator`, `UISelectionFeedbackGenerator`, `UINotificationFeedbackGenerator`) для приложения **«Мужская Эстетика»** (`https://malesthetic.pro/app/`).

## Что включено
- **Тактильная отдача (Taptic Engine + CoreHaptics):**
  - `selection` — лёгкий щелчок при переключении вкладок нижнего меню с жидким салатовым кругом, дат, чипов и карточек коллажа стрижек.
  - `soft` — тактильные засечки (как барабан iOS) при горизонтальной прокрутке ленты дат и сетки расписания YClients.
  - `light` / `medium` — отклик на все кнопки, слоты времени и основные CTA (`ЗАПИСАТЬСЯ →`, `Войти через Яндекс ID`).
  - `success` (фирменный двойной импульс `CoreHaptics`) / `error` — подтверждение записи и системные уведомления.
- **Строго вертикальная ориентация (`UIInterfaceOrientationPortrait`)** на уровне iOS.
- **Полный экран от края до края (`#D2D2D2`)** без белых и чёрных полос под Dynamic Island и Home Indicator + иконка `1024×1024` (`#DFFF00` с чёрной монограммой `|M|`).
- **Бесшовный вход без VPN:** `Яндекс ID` и `Telegram OAuth` открываются прямо внутри приложения и сразу возвращают в кабинет без промежуточного окна «Готово».

## Установка на ваш iPhone в 2 нажатия
1. Откройте проект `Malesthetic.xcodeproj` в Xcode.
2. В верхней панели выберите ваш телефон **`iPhone Mo` (iPhone 17 Pro Max)** (при необходимости в вкладке *Signing & Capabilities* войдите в свой Apple ID `Team YCL5U4L56W`) и нажмите **▶ Run (`⌘R`)**.
