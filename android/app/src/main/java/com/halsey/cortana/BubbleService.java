package com.halsey.cortana;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.IBinder;
import android.provider.Settings;
import android.util.DisplayMetrics;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.TextView;

/**
 * A small round Cortana icon that floats over other apps.
 * Tap it to open Cortana. Drag it to move it. It stays in the status bar.
 */
public class BubbleService extends Service {

    private static final String CHANNEL = "cortana_float";
    private static final int NOTE = 42;

    private WindowManager window;
    private View icon;
    private WindowManager.LayoutParams params;
    private float downX;
    private float downY;
    private int startX;
    private int startY;
    private boolean moved;

    @Override
    public void onCreate() {
        super.onCreate();
        startForeground(NOTE, note());
        if (!Settings.canDrawOverlays(this)) {
            stopSelf();
            return;
        }
        window = (WindowManager) getSystemService(WINDOW_SERVICE);
        int size = dp(58);
        icon = makeIcon(size);
        int type = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
        params = new WindowManager.LayoutParams(
                size, size, type,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                android.graphics.PixelFormat.TRANSLUCENT);
        params.gravity = Gravity.TOP | Gravity.START;
        params.x = dp(12);
        params.y = dp(220);
        icon.setOnTouchListener(new View.OnTouchListener() {
            @Override
            public boolean onTouch(View v, MotionEvent event) {
                switch (event.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        downX = event.getRawX();
                        downY = event.getRawY();
                        startX = params.x;
                        startY = params.y;
                        moved = false;
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        float dx = event.getRawX() - downX;
                        float dy = event.getRawY() - downY;
                        if (Math.abs(dx) + Math.abs(dy) > dp(8)) {
                            moved = true;
                        }
                        if (moved) {
                            DisplayMetrics screen = getResources()
                                    .getDisplayMetrics();
                            int size = params.width;
                            int maxX = Math.max(0, screen.widthPixels - size);
                            int maxY = Math.max(0, screen.heightPixels - size);
                            params.x = Math.max(0, Math.min(maxX,
                                    startX + (int) dx));
                            params.y = Math.max(0, Math.min(maxY,
                                    startY + (int) dy));
                            window.updateViewLayout(icon, params);
                        }
                        return true;
                    case MotionEvent.ACTION_UP:
                        if (!moved) {
                            openApp();
                        }
                        return true;
                    case MotionEvent.ACTION_CANCEL:
                        return true;
                    default:
                        return false;
                }
            }
        });
        try {
            window.addView(icon, params);
        } catch (Exception exc) {
            stopSelf();
        }
    }

    private int dp(int value) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP,
                value, getResources().getDisplayMetrics());
    }

    private View makeIcon(int size) {
        TextView view = new TextView(this);
        view.setText("C");
        view.setTextColor(0xFF35D0FF);
        view.setTextSize(TypedValue.COMPLEX_UNIT_SP, 26);
        view.setTypeface(null, Typeface.BOLD);
        view.setGravity(Gravity.CENTER);
        view.setContentDescription("Open Cortana");
        GradientDrawable shape = new GradientDrawable();
        shape.setShape(GradientDrawable.OVAL);
        shape.setColor(0xFF0B1C26);
        shape.setStroke(dp(2), 0xFF35D0FF);
        view.setBackground(shape);
        view.setElevation(dp(6));
        return view;
    }

    private void openApp() {
        Intent open = new Intent(this, MainActivity.class);
        open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                | Intent.FLAG_ACTIVITY_SINGLE_TOP
                | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        try {
            startActivity(open);
        } catch (Exception exc) {
            // The tablet blocked the start. The icon stays on the screen.
        }
    }

    private Notification note() {
        Notification.Builder builder;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationManager manager = getSystemService(
                    NotificationManager.class);
            NotificationChannel channel = new NotificationChannel(CHANNEL,
                    "Cortana floating icon", NotificationManager.IMPORTANCE_LOW);
            channel.setDescription("Keeps the floating Cortana icon on.");
            if (manager != null) {
                manager.createNotificationChannel(channel);
            }
            builder = new Notification.Builder(this, CHANNEL);
        } else {
            builder = new Notification.Builder(this);
        }
        return builder.setContentTitle("Cortana")
                .setContentText("Floating icon is on. Tap it to open.")
                .setSmallIcon(android.R.drawable.ic_menu_view)
                .setOngoing(true)
                .build();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startForeground(NOTE, note());
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        if (window != null && icon != null) {
            try {
                window.removeView(icon);
            } catch (Exception exc) {
                // The view was already gone.
            }
        }
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
