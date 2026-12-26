"""Versioned decisions for the mobile cabinet. No changes to Telegram marketing."""
import hashlib
import json
from datetime import datetime, timezone

OPERATOR = "ИП Мосин Станислав Евгеньевич, ИНН 263409096156, барбершоп «Мужская Эстетика», г. Ставрополь, ул. Лермонтова, 343."
CONTACT = "По вопросам обработки, уточнения и удаления данных или для отзыва согласия обратитесь по телефону +7 962 447-67-47 или напишите на malehaircut@gmail.com."
ACCOUNT = """Согласие на обработку персональных данных

Оператор — """ + OPERATOR + """

Я разрешаю обрабатывать мои данные для доступа к личному кабинету, работы с записями и картой клиента, связи по визитам и оказания запрошенных услуг. Для сотрудников это также вход в рабочий кабинет и доступ к своим рабочим функциям.

В зависимости от выбранных функций это идентификатор аккаунта, имя, телефон, электронная почта и фото профиля, сведения о записях, услугах, пожеланиях, сообщениях, оплате и бонусах, идентификатор сеанса, сведения об устройстве и адрес доставки уведомлений. Не указывайте в сообщениях медицинские сведения.

Оператор может собирать, записывать, систематизировать, хранить, уточнять, извлекать, использовать, передавать для оказания запрошенных услуг, обезличивать, блокировать, удалять и уничтожать данные с помощью автоматизированных средств и без них. Для входа используется выбранный сервис авторизации. Для ведения записей данные передаются в YCLIENTS. При выборе соответствующих функций используются платёжный сервис, сервисы уведомлений и ИИ-ассистент Майя.

Согласие действует до достижения указанных целей или отзыва. Отозвать его можно в профиле в разделе «Согласия» или обратившись к оператору. При отзыве кабинет закроется. Сведения, для обработки которых есть иные законные основания, могут сохраняться. Согласие не распространяется на рекламу.

""" + CONTACT
PROMO_DATA = """Согласие на обработку данных для рекламы

Оператор — """ + OPERATOR + """

Я разрешаю использовать моё имя, идентификатор аккаунта и адрес доставки push-уведомлений только для предложений барбершопа в приложении и его push-уведомлениях. Чтобы предложить повторную запись и услуги за баллы в чате, разрешаю учитывать сведения о записях, прошлых услугах, абонементах и балансе баллов. Разрешаю автоматизированную запись, хранение, использование, передачу идентификатора доставки сервису push, блокирование и удаление для этой цели. Согласие добровольное и действует до достижения цели или отзыва в профиле в разделе «Согласия».

""" + CONTACT
ADVERTISING = """Согласие на получение рекламы

Рекламодатель и отправитель — """ + OPERATOR + """

Я согласен получать рекламу услуг и товаров барбершопа, в том числе акции, скидки и спецпредложения, внутри приложения «Мужская Эстетика» и через его push-уведомления. Другие каналы в это согласие не входят. Согласие добровольное, доступ к кабинету и записи от него не зависят.

Действует до отзыва. Отключить рекламу и обработку данных для неё можно в любой момент в профиле в разделе «Согласия». Служебные сообщения о визитах и работе сохраняются. Системное разрешение на уведомления настраивается отдельно.

""" + CONTACT
TEXTS = {"account":ACCOUNT, "promotion":PROMO_DATA, "ads":ADVERTISING}
MESSENGERS = {"whatsapp":"WhatsApp","telegram":"Telegram"}
for slug,title in MESSENGERS.items():
    TEXTS[slug] = ("Согласие на получение рекламы в "+title+"\n\nРекламодатель и отправитель — "+OPERATOR+
        "\n\nРазрешаю получать по моему подтверждённому номеру в "+title+" персональные предложения, акции и рекламу услуг барбершопа. Это добровольно. Доступ к записи от решения не зависит. Действует до отзыва в профиле в разделе «Согласия», ответом СТОП либо при обращении к оператору.\n\n"+CONTACT)
    TEXTS[slug+"_data"] = ("Обработка данных для рекламы в "+title+"\n\nОператор — "+OPERATOR+
        "\n\nДля подбора предложений и оценки откликов разрешаю оператору собирать, записывать, хранить, уточнять и использовать имя, номер, идентификатор аккаунта, даты визитов, услуги и ответы. Разрешаю передачу номера и текста через ChatPush в "+title+", блокирование и удаление данных. Обработка автоматизированная и без автоматизации. Добровольно, до достижения цели или отзыва в профиле в разделе «Согласия», ответом СТОП или при обращении к оператору.\n\n"+CONTACT)
def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

VERSIONS = {k:"2026-12-14."+sha(t)[:12] for k,t in TEXTS.items()}
CHANNELS = ("app","app_push")


class Pending(Exception):
    pass


class Invalid(Exception):
    pass


def install(db):
    with db._db() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS app_consent_documents(
             version TEXT PRIMARY KEY, purpose TEXT NOT NULL, content TEXT NOT NULL, digest TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS app_consent_events(
             id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL, purpose TEXT NOT NULL,
             decision INTEGER NOT NULL CHECK(decision IN (0,1)), version TEXT NOT NULL,
             recorded_at TEXT NOT NULL, source TEXT NOT NULL, session_ref TEXT NOT NULL,
             FOREIGN KEY(version) REFERENCES app_consent_documents(version));
            CREATE TABLE IF NOT EXISTS maya_consent_context(
                event_id INTEGER PRIMARY KEY REFERENCES app_consent_events(id) ON DELETE CASCADE,
                phone_hash TEXT, entry TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_app_consent ON app_consent_events(client_id,purpose,id);
        """)
        for name,text in TEXTS.items():
            c.execute("INSERT OR IGNORE INTO app_consent_documents VALUES(?,?,?,?)",
                      (VERSIONS[name],name,text,sha(text)))
            saved=c.execute("SELECT content FROM app_consent_documents WHERE version=?",(VERSIONS[name],)).fetchone()
            if not saved or saved[0]!=text:raise RuntimeError("Consent document mismatch")


def _status(c,db,cid):
    rows={}
    if cid:
        for name in TEXTS:
            r=c.execute("""SELECT id,decision,version,recorded_at FROM app_consent_events
                         WHERE client_id=? AND purpose=? ORDER BY id DESC LIMIT 1""",(cid,name)).fetchone()
            if r:rows[name]=r
    def choice(name):
        r=rows.get(name)
        if r and r["version"]==VERSIONS[name]:
            return bool(r["decision"])
        return None
    pd=choice("account") is True
    if pd:
        shared=c.execute("""SELECT consent_given FROM consents
          WHERE client_id=? AND consent_version=? ORDER BY id DESC LIMIT 1""",(cid,db.CONSENT_VERSION)).fetchone()
        pd=bool(shared and shared[0])
    ads=choice("ads")
    if ads is not None and choice("promotion")!=ads:ads=None
    rev=max((r["id"] for k,r in rows.items() if k in ("account","ads","promotion")),default=0)
    msg_rev=max((r["id"] for r in rows.values()),default=0)
    options={k:bool(pd and choice(k) and choice(k+"_data")) for k in MESSENGERS}
    for k in MESSENGERS:
        if options[k]:
            options[k] = bool(c.execute("""SELECT 1 FROM maya_consent_context x JOIN clients u
                  ON u.id=? AND u.phone_hash=x.phone_hash WHERE event_id=? AND x.phone_hash<>''""",
                  (cid,rows[k]['id'])).fetchone())
    return {"account":pd,"ads":ads,"ready":pd and ads is not None,"revision":rev,
            "messengers":options,"msg_rev":msg_rev,"versions":VERSIONS,"texts":TEXTS,"dates":{k:r["recorded_at"] for k,r in rows.items()}}


def status(db, cid):
    with db._db() as c:
        return _status(c,db,cid)


def withdraw_ads(c,cid,source,ref):
    """Honor new stop requests across active offers without rewriting earlier decisions."""
    now=datetime.now(timezone.utc).isoformat(timespec='seconds')
    for key in ("ads","promotion","telegram","telegram_data","whatsapp","whatsapp_data"):
        row=c.execute("SELECT decision FROM app_consent_events WHERE client_id=? AND purpose=? ORDER BY id DESC LIMIT 1",
                      (cid,key)).fetchone()
        if row and row[0]:
            c.execute("""INSERT INTO app_consent_events(client_id,purpose,decision,version,recorded_at,source,session_ref)
                        VALUES(?,?,0,?,?,?,?)""",(cid,key,VERSIONS[key],now,source,ref))
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='maya_requests'").fetchone():
        c.execute("""UPDATE maya_requests SET status='canceled' WHERE status='pending' AND
            token IN (SELECT token FROM maya_invites WHERE client=?)""",(cid,))


def permitted(c, db, cid, channel, state=None):
    """Service replies are separate. No advertising via SMS, ChatPush or the legacy bot."""
    if not cid or channel not in CHANNELS:return False
    current=state if state is not None else _status(c,db,cid)
    if not current["ready"] or current["ads"] is not True:return False
    if c.execute("""SELECT 1 FROM clients u JOIN maya_stops s ON s.fingerprint=u.phone_hash
                    WHERE u.id=?""",(cid,)).fetchone():return False
    pref=c.execute('SELECT prefs FROM notify_prefs WHERE client_id=?',(cid,)).fetchone()
    if pref:
        try:
            if json.loads(pref[0]).get("marketing",True) is not True:return False
        except (ValueError,TypeError,AttributeError):
            return False
    return True


def may_send(db, cid, channel):
    if channel not in CHANNELS:return False
    try:
        with db._db() as c:return permitted(c,db,cid,channel)
    except Exception:
        return False


def decide(db, ident, payload, *, revoked_sessions=None, entry="profile"):
    """The authenticated identity is the only source of the affected account."""
    if not isinstance(payload,dict):raise Invalid
    kind=payload.get("purpose")
    yes=payload.get("accept")
    if not isinstance(kind,str):raise Invalid
    channel=kind in MESSENGERS
    if not channel and kind not in ("account","ads") or not isinstance(yes,bool):raise Invalid
    if type(payload.get("revision")) is not int or not ident.get("session_token"):raise Invalid
    keys={"purpose","accept","revision","version"}
    if channel:
        keys.update(("data_version","data"))
        if payload.get("data") is not yes or payload.get("data_version")!=VERSIONS[kind+"_data"]:raise Invalid
    if kind=="ads":
        keys.update(("promotion_version","promotion"))
        if payload.get("promotion") is not yes or payload.get("promotion_version")!=VERSIONS["promotion"]:
            raise Invalid
    if set(payload)!=keys or payload.get("version")!=VERSIONS[kind]:raise Invalid
    uid=ident["chat_id"]
    cid=ident["client_id"]
    if not cid:
        if kind!="account" or not yes:raise Invalid
        cid=db.get_or_create_client(uid)
    with db._db() as c:
        c.execute("BEGIN IMMEDIATE")
        active=c.execute("""SELECT 1 FROM web_sessions w JOIN clients u ON u.id=? AND u.telegram_chat_id=?
                         WHERE w.token=? AND w.revoked=0 AND w.expires_at>=? AND (w.chat_id=u.telegram_chat_id
                         OR (COALESCE(w.chat_id,0)=0 AND w.phone_hash<>'' AND w.phone_hash=u.phone_hash))""",
                         (cid,uid,ident["session_token"],datetime.now().isoformat(timespec="seconds"))).fetchone()
        if not active:raise Invalid
        current=_status(c,db,cid)
        if current["msg_rev" if channel else "revision"]!=payload["revision"]:raise Invalid
        if channel and (not current["ready"] or (yes and not c.execute(
            "SELECT 1 FROM clients WHERE id=? AND length(phone_hash)>0",(cid,)).fetchone())):raise Invalid
        if kind=="ads" and not current["account"]:raise Invalid
        if (current["messengers"][kind] if channel else current[kind]) is yes:return current
        now=datetime.now(timezone.utc).isoformat(timespec="seconds")
        def event(name,value):
            event_id=c.execute("""INSERT INTO app_consent_events(client_id,purpose,decision,version,
                      recorded_at,source,session_ref) VALUES (?,?,?,?,?,?,?)""",
                      (cid,name,int(value),VERSIONS[name],now,"club_app",sha(ident['session_token'])[:32])).lastrowid
            origin=entry if entry in ('reception','booking','profile','login') else 'profile'
            c.execute('INSERT INTO maya_consent_context SELECT ?,phone_hash,? FROM clients WHERE id=?',
                      (event_id,origin,cid))
        if channel:
            event(kind+"_data",yes)
            event(kind,yes)
        elif kind=="account":
            event("account",yes)
            shared=c.execute("""SELECT consent_given,source FROM consents WHERE client_id=?
                       AND consent_version=? ORDER BY id DESC LIMIT 1""",(cid,db.CONSENT_VERSION)).fetchone()
            # Keep independent bot decisions intact when access to this app is withdrawn.
            if (yes and (not shared or not shared[0])) or (not yes and shared and shared[1]=="club_app_explicit"):
                c.execute("""INSERT INTO consents(client_id,consent_given,consent_at,consent_version,source)
                          VALUES(?,?,?,?,?)""",(cid,int(yes),db._now(),db.CONSENT_VERSION,"club_app_explicit"))
            if not yes:
                event("promotion",False)
                event("ads",False)
                for key in MESSENGERS:
                    if current["messengers"][key]:
                        event(key+"_data",False)
                        event(key,False)
                if c.execute("SELECT 1 FROM sqlite_master WHERE name='maya_requests'").fetchone():
                    c.execute("""UPDATE maya_requests SET status='canceled' WHERE status='pending'
                        AND token IN (SELECT token FROM maya_invites WHERE client=?)""",(cid,))
                tokens=[r[0] for r in c.execute("""SELECT token FROM web_sessions WHERE revoked=0 AND
                         (chat_id=? OR (COALESCE(chat_id,0)=0 AND phone_hash<>'' AND
                         phone_hash=(SELECT phone_hash FROM clients WHERE id=?)))""", (uid,cid))]
                c.executemany("UPDATE web_sessions SET revoked=1 WHERE token=?", ((t,) for t in tokens))
                if revoked_sessions is not None:
                    revoked_sessions.extend(tokens)
        else:
            event("promotion",yes)
            event("ads",yes)
        return _status(c,db,cid)
