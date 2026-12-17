package com.halsey.cortana;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.URL;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * The tablet side. It shows the page that the PC serves, so all the thinking
 * stays on the PC.
 *
 * It finds the PC by itself: it looks at every address on this Wi-Fi for the
 * Cortana page and opens the first one that answers. The owner does not type
 * an address. The saved address is tried first, so the next start is instant.
 */
public class MainActivity extends Activity {

    private static final String KEY = "address";
    private static final String KEY_FLOAT = "float";
    private static final int PORT = 8756;
    private static final int REQUEST_OVERLAY = 2;
    private static final int REQUEST_NOTIFY = 3;
    private static final String MARK = "<title>Cortana</title>";

    private WebView web;
    private TextView where;
    private Button floatButton;
    private SharedPreferences prefs;
    private boolean searching;
    private boolean autoSearched;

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
        where.setText("Looking for the PC...");
        bar.addView(where, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        bar.addView(button("Find", v -> find()));
        bar.addView(button("Set", v -> askAddress()));
        floatButton = button("Icon on", v -> toggleFloat());
        bar.addView(floatButton);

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
                    failed(String.valueOf(error.getDescription()));
                }
            }

            @Override
            public void onReceivedHttpError(WebView view,
                                            WebResourceRequest request,
                                            WebResourceResponse response) {
                if (request.isForMainFrame()) {
                    failed("The PC answered with code "
                            + response.getStatusCode() + ".");
                }
            }
        });

        page.addView(bar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));
        page.addView(web, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(page);

        updateFloatButton();
        if (wantsFloat() && !canFloat()
                && !prefs.getBoolean("asked_float", false)) {
            prefs.edit().putBoolean("asked_float", true).apply();
            askFloatPermission();
        }

        String address = prefs.getString(KEY, "");
        if (address.isEmpty()) {
            find();
        } else {
            where.setText(address);
            web.loadUrl(address);
        }
    }

    private boolean wantsFloat() {
        return prefs.getBoolean(KEY_FLOAT, true);
    }

    private void updateFloatButton() {
        boolean on = wantsFloat();
        floatButton.setText(on ? "Icon on" : "Icon off");
        floatButton.setTextColor(on ? 0xFF35D0FF : 0xFF6F8A99);
    }

    private void toggleFloat() {
        boolean on = !wantsFloat();
        prefs.edit().putBoolean(KEY_FLOAT, on).apply();
        updateFloatButton();
        if (!on) {
            stopService(new Intent(this, BubbleService.class));
        } else if (canFloat()) {
            startBubble();
        } else {
            askFloatPermission();
        }
    }

    private boolean canFloat() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.M
                || Settings.canDrawOverlays(this);
    }

    private void askFloatPermission() {
        if (canFloat()) {
            startBubble();
            return;
        }
        try {
            Intent intent = new Intent(
                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    Uri.parse("package:" + getPackageName()));
            startActivityForResult(intent, REQUEST_OVERLAY);
        } catch (Exception exc) {
            Toast.makeText(this,
                    "Allow display over other apps for Cortana.",
                    Toast.LENGTH_LONG).show();
        }
    }

    private void startBubble() {
        if (!wantsFloat() || !canFloat()) {
            return;
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{
                    Manifest.permission.POST_NOTIFICATIONS}, REQUEST_NOTIFY);
        }
        Intent service = new Intent(this, BubbleService.class);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            startForegroundService(service);
        } else {
            startService(service);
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

    /** The page did not open. Say why, then look for the PC once by itself. */
    private void failed(String reason) {
        showHelp(reason);
        if (!autoSearched) {
            autoSearched = true;
            find();
        }
    }

    /** Look for the Cortana page on this Wi-Fi, then open it. */
    private void find() {
        if (searching) {
            return;
        }
        searching = true;
        where.setText("Looking for the PC...");
        web.loadDataWithBaseURL(null, waiting(), "text/html", "utf-8", null);
        new Thread(() -> {
            String found = search();
            runOnUiThread(() -> {
                searching = false;
                if (found == null) {
                    showHelp("No PC with Cortana answered on this Wi-Fi.");
                    return;
                }
                prefs.edit().putString(KEY, found).apply();
                where.setText(found);
                web.loadUrl(found);
            });
        }).start();
    }

    /** Every address on the local network, with the port, is asked at once. */
    private String search() {
        List<String> bases = localBases();
        if (bases.isEmpty()) {
            return null;
        }
        ExecutorService pool = Executors.newFixedThreadPool(32);
        AtomicReference<String> hit = new AtomicReference<>();
        for (String base : bases) {
            for (int i = 1; i < 255; i++) {
                final String url = "http://" + base + "." + i + ":" + PORT + "/";
                pool.execute(() -> {
                    if (hit.get() != null) {
                        return;
                    }
                    if (probe(url) != null) {
                        hit.compareAndSet(null, url);
                    }
                });
            }
        }
        pool.shutdown();
        try {
            pool.awaitTermination(20, TimeUnit.SECONDS);
        } catch (InterruptedException exc) {
            Thread.currentThread().interrupt();
        }
        return hit.get();
    }

    /** The answer, if this address is the Cortana page. */
    private String probe(String url) {
        HttpURLConnection link = null;
        try {
            link = (HttpURLConnection) new URL(url).openConnection();
            link.setConnectTimeout(400);
            link.setReadTimeout(700);
            link.setUseCaches(false);
            if (link.getResponseCode() != 200) {
                return null;
            }
            StringBuilder text = new StringBuilder();
            try (InputStream in = link.getInputStream()) {
                byte[] buf = new byte[1024];
                int n;
                while (text.length() < 4096 && (n = in.read(buf)) > 0) {
                    text.append(new String(buf, 0, n, "utf-8"));
                }
            }
            return text.toString().contains(MARK) ? url : null;
        } catch (Exception exc) {
            return null;
        } finally {
            if (link != null) {
                link.disconnect();
            }
        }
    }

    /** The first three numbers of every address this tablet has. */
    private List<String> localBases() {
        List<String> bases = new ArrayList<>();
        try {
            for (NetworkInterface card
                    : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!card.isUp() || card.isLoopback()) {
                    continue;
                }
                for (InterfaceAddress one : card.getInterfaceAddresses()) {
                    InetAddress address = one.getAddress();
                    if (address == null || address.getAddress().length != 4) {
                        continue;
                    }
                    String text = address.getHostAddress();
                    String base = text.substring(0, text.lastIndexOf('.'));
                    if (!bases.contains(base)) {
                        bases.add(base);
                    }
                }
            }
        } catch (Exception exc) {
            // No network: the search returns nothing and the help page shows.
        }
        return bases;
    }

    private void askAddress() {
        EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        String current = prefs.getString(KEY, "http://");
        field.setText(current);
        field.setSelection(field.getText().length());
        new AlertDialog.Builder(this)
                .setTitle("PC address")
                .setMessage("The app finds the PC by itself. Type an address"
                        + " only if it does not."
                        + "\nStart this on the PC first: python cortana.py --serve")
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
                    where.setText(url);
                    web.loadUrl(url);
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    private String waiting() {
        return "<html><head><meta name='viewport' "
                + "content='width=device-width, initial-scale=1'>"
                + "<title>Cortana search</title></head>"
                + "<body style='background:#0b1c26;color:#d8eef8;"
                + "font:20px monospace;padding:24px;line-height:1.6'>"
                + "<h2 style='color:#35d0ff'>Cortana</h2>"
                + "<p>Looking for the PC on this Wi-Fi...</p>"
                + "<p style='color:#6f8a99'>This takes a few seconds.</p>"
                + "</body></html>";
    }

    /** A page with the steps, so a failed load is never a black screen. */
    private void showHelp(String reason) {
        where.setText("PC not found");
        String html = "<html><head><meta name='viewport' "
                + "content='width=device-width, initial-scale=1'>"
                + "<title>Cortana help</title></head>"
                + "<body style='background:#0b1c26;color:#d8eef8;"
                + "font:18px monospace;padding:22px;line-height:1.6'>"
                + "<h2 style='color:#35d0ff'>Cortana</h2>"
                + "<p>Cannot open the page on the PC.</p>"
                + "<p style='color:#6f8a99'>" + escape(reason) + "</p>"
                + "<p>1. On the PC, run:<br><b>python cortana.py --serve</b></p>"
                + "<p>2. Keep the tablet and the PC on the same Wi-Fi.</p>"
                + "<p>3. Press <b>Find</b> to look again.</p>"
                + "<p>4. If it still fails, let Python through the Windows"
                + " firewall (private network).</p>"
                + "<p>5. Or press <b>Set</b> and type the address the PC"
                + " shows, for example:<br><b>http://192.168.1.213:8756/</b></p>"
                + "</body></html>";
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
    }

    private static String escape(String text) {
        return String.valueOf(text).replace("&", "&amp;")
                .replace("<", "&lt;").replace(">", "&gt;");
    }

    @Override
    protected void onResume() {
        super.onResume();
        updateFloatButton();
        if (wantsFloat() && canFloat()) {
            startBubble();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode,
                                    Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_OVERLAY) {
            if (canFloat() && wantsFloat()) {
                startBubble();
            } else if (!canFloat()) {
                Toast.makeText(this,
                        "Cortana needs the floating icon permission.",
                        Toast.LENGTH_LONG).show();
            }
        }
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
