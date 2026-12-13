package com.halsey.cortana;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * The tablet side. It shows the page that the PC serves, so all the thinking
 * stays on the PC. The bar on top always shows the address, so the screen is
 * never empty: it can always ask for the address or reload.
 */
public class MainActivity extends Activity {

    private static final String KEY = "address";

    private WebView web;
    private TextView where;
    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences("cortana", MODE_PRIVATE);

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(0xFF0B1C26);

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(24, 12, 12, 12);
        bar.setBackgroundColor(0xFF12222D);

        where = new TextView(this);
        where.setTextColor(0xFF6F8A99);
        where.setTextSize(14);
        where.setSingleLine(true);
        where.setText("No PC address yet");
        bar.addView(where, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        bar.addView(button("Set", v -> askAddress()));
        bar.addView(button("Reload", v -> load()));

        web = new WebView(this);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.setBackgroundColor(0xFF0B1C26);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                if (request.isForMainFrame()) {
                    showHelp(String.valueOf(error.getDescription()));
                }
            }
        });

        page.addView(bar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));
        page.addView(web, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(page);

        String address = prefs.getString(KEY, "");
        if (address.isEmpty()) {
            showHelp("The PC address is not set.");
            askAddress();
        } else {
            load();
        }
    }

    private Button button(String text, View.OnClickListener onClick) {
        Button button = new Button(this);
        button.setText(text);
        button.setTextColor(0xFF35D0FF);
        button.setBackgroundColor(0x00000000);
        button.setOnClickListener(onClick);
        return button;
    }

    private void load() {
        String address = prefs.getString(KEY, "");
        if (address.isEmpty()) {
            showHelp("The PC address is not set.");
            return;
        }
        where.setText(address);
        web.loadUrl(address);
    }

    private void askAddress() {
        EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        String current = prefs.getString(KEY, "http://");
        field.setText(current);
        field.setSelection(field.getText().length());
        new AlertDialog.Builder(this)
                .setTitle("PC address")
                .setMessage("Start this on the PC first: python cortana.py --serve"
                        + "\nThen type the address that the PC shows.")
                .setView(field)
                .setPositiveButton("Open", (dialog, which) -> {
                    String url = field.getText().toString().trim();
                    if (url.isEmpty()) {
                        return;
                    }
                    if (!url.startsWith("http")) {
                        url = "http://" + url;
                    }
                    prefs.edit().putString(KEY, url).apply();
                    load();
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    /** A page with the steps, so a failed load is never a black screen. */
    private void showHelp(String reason) {
        String address = prefs.getString(KEY, "");
        if (!address.isEmpty()) {
            where.setText(address);
        }
        String html = "<html><head><meta name='viewport' "
                + "content='width=device-width, initial-scale=1'></head>"
                + "<body style='background:#0b1c26;color:#d8eef8;"
                + "font:18px monospace;padding:22px;line-height:1.6'>"
                + "<h2 style='color:#35d0ff'>Cortana</h2>"
                + "<p>Cannot open the page on the PC.</p>"
                + "<p style='color:#6f8a99'>" + escape(reason) + "</p>"
                + "<p>1. On the PC, run:<br><b>python cortana.py --serve</b></p>"
                + "<p>2. Keep the tablet and the PC on the same Wi-Fi.</p>"
                + "<p>3. Press <b>Set</b> and type the address the PC shows,"
                + " for example:<br><b>http://192.168.1.213:8756/</b></p>"
                + "<p>4. If it still fails, let Python through the Windows"
                + " firewall.</p></body></html>";
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
    }

    private static String escape(String text) {
        return String.valueOf(text).replace("&", "&amp;")
                .replace("<", "&lt;").replace(">", "&gt;");
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
