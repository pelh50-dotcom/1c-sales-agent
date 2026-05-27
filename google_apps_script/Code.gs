/**
 * Google Apps Script Web App endpoint for our landing.
 *
 * Accepts:
 * - application/x-www-form-urlencoded (preferred; used by sendBeacon/fetch no-cors)
 * - text/plain with urlencoded body (sometimes happens with sendBeacon)
 * - application/json (optional)
 */

var DEFAULT_SHEET_ID = "1TcM7UyQozxuaGhgNOpsxWCSeG49aEKDp2-YVBwVupbc";
var DEFAULT_SHEET_NAME = "Leads";
var DEFAULT_TELEGRAM_CHAT_ID = "-1003910512732";

function doGet() {
  return jsonResponse({ ok: true, hint: "POST a lead" }, 200);
}

function doPost(e) {
  var startTime = Date.now();

  try {
    var props = PropertiesService.getScriptProperties();
    var SHEET_ID = safeStr(props.getProperty("SHEET_ID")) || DEFAULT_SHEET_ID;
    var SHEET_NAME = safeStr(props.getProperty("SHEET_NAME")) || DEFAULT_SHEET_NAME;
    var TELEGRAM_BOT_TOKEN = safeStr(props.getProperty("TELEGRAM_BOT_TOKEN"));
    var TELEGRAM_CHAT_ID = safeStr(props.getProperty("TELEGRAM_CHAT_ID")) || DEFAULT_TELEGRAM_CHAT_ID;

    if (!SHEET_ID) return jsonResponse({ ok: false, error: "SHEET_ID is not set" }, 500);

    var p = parsePayload_(e);

    var createdAt = safeStr(p.createdAt) || new Date().toISOString();
    var leadId = safeStr(p.lead_id) || ("lead_" + Utilities.getUuid());
    var fio = parseFio_(safeStr(p.full_name));

    var lead = {
      receivedAt: new Date().toISOString(),
      createdAt: createdAt,
      lead_id: leadId,
      full_name: safeStr(p.full_name),
      last_name: fio.last_name,
      first_name: fio.first_name,
      patronymic: fio.patronymic,
      phone: safeStr(p.phone),
      telegram: safeStr(p.telegram),
      company: safeStr(p.company),
      scale: safeStr(p.scale),
      processes: safeStr(p.processes),
      systems: safeStr(p.systems),
      task: safeStr(p.task),
      page_url: safeStr(p.page_url),
      referrer: safeStr(p.referrer),
      language: safeStr(p.language),
      timezone_offset_min: safeStr(p.timezone_offset_min),
      consent: safeStr(p.consent),
      utm_source: safeStr(p.utm_source),
      utm_medium: safeStr(p.utm_medium),
      utm_campaign: safeStr(p.utm_campaign),
      utm_content: safeStr(p.utm_content),
      utm_term: safeStr(p.utm_term),
      status: "new",
      user_agent: safeStr(p.user_agent)
    };

    var sheetOk = true;
    var sheetErr = "";
    try {
      appendLeadToSheet_(SHEET_ID, SHEET_NAME, lead);
    } catch (err) {
      sheetOk = false;
      sheetErr = String(err && err.message ? err.message : err);
      lead.sheet_error = sheetErr;
    }

    // Always try Telegram so we can see errors even when Sheets fails.
    try {
      if (TELEGRAM_BOT_TOKEN && TELEGRAM_CHAT_ID) {
        var tgText = buildTelegramMessage_(lead, Date.now() - startTime);
        sendTelegramMessage_(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, tgText);
      }
    } catch (tgErr) {
      // ignore
    }

    if (!sheetOk) {
      return jsonResponse({ ok: false, error: "Sheets write failed", details: sheetErr }, 500);
    }
    return jsonResponse({ ok: true }, 200);
  } catch (err) {
    return jsonResponse({ ok: false, error: err && err.message ? err.message : String(err) }, 500);
  }
}

function parsePayload_(e) {
  var p = (e && e.parameter) ? e.parameter : {};

  if (e && e.postData && e.postData.contents) {
    var body = String(e.postData.contents || "");
    var ct = String(e.postData.type || e.postData.contentType || "").toLowerCase();
    var trimmed = body.trim();

    if (ct.indexOf("application/json") >= 0 || (trimmed && trimmed.charAt(0) === "{")) {
      try {
        var obj = JSON.parse(body);
        if (obj && typeof obj === "object") return obj;
      } catch (jsonErr) {
        // ignore
      }
    }

    if (!p || Object.keys(p).length === 0) {
      return parseUrlEncoded_(body);
    }
  }

  return p;
}

function parseUrlEncoded_(body) {
  var out = {};
  var s = String(body || "").trim();
  if (!s) return out;
  if (s.charAt(0) === "?") s = s.slice(1);

  var pairs = s.split("&");
  for (var i = 0; i < pairs.length; i++) {
    var part = pairs[i];
    if (!part) continue;
    var idx = part.indexOf("=");
    var k = idx >= 0 ? part.slice(0, idx) : part;
    var v = idx >= 0 ? part.slice(idx + 1) : "";
    if (!k) continue;
    k = decodeURIComponent(k.replace(/\+/g, " "));
    v = decodeURIComponent(String(v).replace(/\+/g, " "));
    out[k] = v;
  }
  return out;
}

function appendLeadToSheet_(sheetId, sheetName, lead) {
  var ss = SpreadsheetApp.openById(sheetId);
  var sheet = ss.getSheetByName(sheetName);
  if (!sheet) sheet = ss.insertSheet(sheetName);

  var headers = [
    "receivedAt",
    "createdAt",
    "lead_id",
    "full_name",
    "last_name",
    "first_name",
    "patronymic",
    "phone",
    "telegram",
    "company",
    "scale",
    "processes",
    "systems",
    "task",
    "page_url",
    "referrer",
    "language",
    "timezone_offset_min",
    "consent",
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_content",
    "utm_term",
    "status",
    "user_agent"
  ];

  if (sheet.getLastRow() === 0) {
    sheet.appendRow(headers);
    sheet.setFrozenRows(1);
  }

  var row = [];
  for (var i = 0; i < headers.length; i++) {
    var key = headers[i];
    row.push(lead[key] || "");
  }
  sheet.appendRow(row);
}

function buildTelegramMessage_(lead, durationMs) {
  var lines = [];
  lines.push("Новая заявка: Экспресс-Аудит 1С");
  lines.push("ID: " + safeStr(lead.lead_id));
  lines.push("");
  if (lead.full_name) lines.push("ФИО: " + safeStr(lead.full_name));
  if (lead.phone) lines.push("Телефон: " + safeStr(lead.phone));
  if (lead.telegram) lines.push("Telegram: " + safeStr(lead.telegram));
  if (lead.company) lines.push("Компания/ниша: " + safeStr(lead.company));
  if (lead.scale) lines.push("Масштаб: " + safeStr(lead.scale));
  if (lead.processes) lines.push("Процессы: " + safeStr(lead.processes));
  if (lead.systems) lines.push("Системы: " + safeStr(lead.systems));
  lines.push("");
  lines.push("Описание/задача:");
  lines.push(lead.task || "-");
  if (lead.page_url) {
    lines.push("");
    lines.push("Страница: " + safeStr(lead.page_url));
  }
  if (lead.sheet_error) {
    lines.push("");
    lines.push("ВНИМАНИЕ: запись в Google Sheets не удалась.");
    lines.push("Ошибка: " + safeStr(lead.sheet_error));
  }
  lines.push("");
  lines.push("Обработка: " + safeStr(String(durationMs)) + "ms");

  var text = lines.join("\n");
  if (text.length > 3800) text = text.slice(0, 3790) + "…";
  return text;
}

function sendTelegramMessage_(token, chatId, text) {
  var url = "https://api.telegram.org/bot" + token + "/sendMessage";
  var payload = {
    chat_id: chatId,
    text: text,
    disable_web_page_preview: true
  };
  UrlFetchApp.fetch(url, {
    method: "post",
    contentType: "application/json",
    payload: JSON.stringify(payload),
    muteHttpExceptions: true
  });
}

function jsonResponse(obj, statusCode) {
  var out = ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
  // setResponseCode is not available in all Apps Script runtimes; guard it.
  if (typeof out.setResponseCode === "function") {
    out.setResponseCode(statusCode);
  }
  return out;
}

function safeStr(v) {
  if (v === null || v === undefined) return "";
  return String(v).trim();
}

function parseFio_(fullName) {
  var raw = safeStr(fullName).replace(/\s+/g, " ");
  if (!raw) return { last_name: "", first_name: "", patronymic: "" };
  var parts = raw.split(" ");
  return {
    last_name: parts[0] || "",
    first_name: parts[1] || "",
    patronymic: parts.slice(2).join(" ") || ""
  };
}
