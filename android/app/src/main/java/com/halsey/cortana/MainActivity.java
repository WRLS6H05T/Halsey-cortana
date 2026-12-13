package com.halsey.cortana;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.view.ViewGroup;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;

/**
 * The tablet side. It shows the page that the PC serves, so all the thinking
 * stays on the PC. A long press asks for the PC address.
 */
public class MainActivity extends Activity {

    private static final String KEY = "address";

    private WebView web;
    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences("cortana", MODE_PRIVATE);

        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        web.setWebViewClient(new WebViewClient());
        web.setBackgroundColor(0xFF0B1C26);
        root.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);

        root.setOnLongClickListener(v -> {
            askAddress();
            return true;
        });

        String address = prefs.getString(KEY, "");
        if (address.isEmpty()) {
            askAddress();
        } else {
            web.loadUrl(address);
        }
    }

    private void askAddress() {
        EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        field.setText(prefs.getString(KEY, "http://"));
        new AlertDialog.Builder(this)
                .setTitle("PC address")
                .setMessage("This is the address that the PC shows for: "
                        + "python cortana.py --serve")
                .setView(field)
                .setPositiveButton("Open", (dialog, which) -> {
                    String url = field.getText().toString().trim();
                    if (!url.startsWith("http")) {
                        url = "http://" + url;
                    }
                    prefs.edit().putString(KEY, url).apply();
                    web.loadUrl(url);
                })
                .setNegativeButton("Cancel", null)
                .show();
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
