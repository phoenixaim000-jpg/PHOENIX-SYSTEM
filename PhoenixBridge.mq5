#property copyright "PHOENIX SYSTEM"
#property version   "1.00"

input string InpEndpointUrl = "http://127.0.0.1:8765/api/mql5/events";
input string InpProjectId   = "your_project_id";
input int    InpTimerSec    = 10;

int OnInit()
{
   if(MQLInfoInteger(MQL_TESTER))
   {
      Print("Strategy TesterではWebRequestが制限されるため実チャートで確認してください。");
   }
   EventSetTimer(InpTimerSec);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
}

void OnTimer()
{
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);

   string json_str = StringFormat(
      "{\"project_id\":\"%s\",\"symbol\":\"%s\",\"event_type\":\"tick_snapshot\",\"bid\":%.5f,\"ask\":%.5f,\"balance\":%.2f}",
      InpProjectId, _Symbol, bid, ask, balance
   );

   char post_data[];
   char result_data[];
   string result_headers;

   // UTF-8変換し、末尾のヌル終端文字を除外して送信する
   int len = StringToCharArray(json_str, post_data, 0, WHOLE_ARRAY, CP_UTF8);
   if(len > 1)
      ArrayResize(post_data, len - 1);
   else
      ArrayResize(post_data, 0);

   string headers = "Content-Type: application/json\r\n";
   ResetLastError();
   int status = WebRequest("POST", InpEndpointUrl, headers, 5000, post_data, result_data, result_headers);

   if(status == -1)
   {
      int err = GetLastError();
      PrintFormat("WebRequest失敗: HTTP=%d, LastError=%d（URL許可リスト設定を確認してください）", status, err);
   }
   else
   {
      string resp_text = CharArrayToString(result_data, 0, WHOLE_ARRAY, CP_UTF8);
      PrintFormat("受信成功: HTTP=%d, Body=%s", status, resp_text);
   }
}
