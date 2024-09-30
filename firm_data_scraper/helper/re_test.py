import email_helper
from email_validator import validate_email, EmailNotValidError

emails = [
    "vasb@sbgb-trouneqg-wran.qr",
    "obo.orvqfpung@nepbe.qr",
    "backes-bau@backes-bau.de.",
    "info@domain.com",
    "info@domain.comwww",
    "info@domain.com.au",
    "info@domain.com.auwww",
]

old = [
    "info@malerbetrieb-esen.de",
    "test-mail@biegner-technik.de",
    "email@pflege-harmonie.de",
    "info@koch-fliesen.info",
    "kontakt@tischlerei-fritsch.de",
    "x22Stefan.Reinhold@ergo.de",
    "%22Stefan.Reinhold@ergo.de",
    "test@domain.com",
    "info@autolackiererei-mikesch.de.",
    "kontakt@restaurant-herrenhaus.deoder",
    "www.24fun.com.info@24fun.ch",
    "hello@aatkings.com.au",
    "info@tischlerei-michael-riehl.deInternet",
    "info@trommer.bayern",
    "24happyclean@gmail.com",
    "test@gmail.comwww",
    "test@gmail.dewww",
    "8619-56info@jobst-mobile.de",
    "20kontakt@natursteinarbeiten.net",
    "6888metzgerei@rainerschilling.dehttp",
    "79795306hallo@agenturunbunt.dehttps",
    "42info@das-haarfrei-institut.comwww.das-haarfrei-institut.comSteuernummer",
    "info@steinebau.de",
    "info@steinebau.co.uk",
    "49grad.mainz@gmail.com",
    "123@diegaertner-gdbr.de",
    "0ZyhI2b9z8xM4vitV@L15u6F-SGBJjEWD7ATRKnlQeCgsmHPqpNU3awYd.OXor",
    "90@griebsch.csgcloud.de",
    "vasb@4pbbxf.qr",
]


for email in emails:
    print("normal: " + email)
    print("cleaned: " + email_helper.clean_email(email))
