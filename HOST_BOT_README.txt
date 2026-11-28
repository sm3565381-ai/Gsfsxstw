KAWSAR HTML HOST BOT
====================

1) BotFather থেকে টোকেন নাও
2) বটকে তোমার চ্যানেলে Admin করো (member list দেখতে লাগে)
3) চালাও:

   export BOT_TOKEN="123:ABC"
   export ADMIN_ID="তোমার_telegram_id"
   export FORCE_SUB_CHAT="@TC_COMMIUNITY"
   export FORCE_SUB_URL="https://t.me/TC_COMMIUNITY"

   pip install -r requirements_host_bot.txt
   python KAWSAR_HTML_HOST_BOT.py

ডিফল্ট হোস্টিং: catbox.moe (লিংক সাথে সাথে কাজ করে)

EdgeOne নিজের ওয়েবহুক থাকলে:
   export EDGEONE_DEPLOY_URL="https://your-deploy-api.com/upload"
   export EDGEONE_DEPLOY_TOKEN="optional"

VPS + nginx:
   export LOCAL_HOST_DIR="/var/www/html-host"
   export PUBLIC_BASE_URL="https://your-domain.com"
