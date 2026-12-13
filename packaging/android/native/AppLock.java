package org.nmdp.security;

import android.app.Activity;
import android.app.Application;
import android.app.KeyguardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import androidx.biometric.BiometricManager;
import androidx.biometric.BiometricPrompt;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.FragmentActivity;

/** Local device gate; does not replace the application's account authorization. */
public final class AppLock implements Application.ActivityLifecycleCallbacks {
    private final FragmentActivity activity;
    private final View content;
    private final FrameLayout cover;
    private final TextView message;
    private final Button unlock;
    private final Button settings;
    private final BiometricPrompt prompt;
    private final int authenticators;
    private boolean locked = false;
    private boolean pending = false;
    private boolean resumed = true;
    private boolean destroyed = false;
    private boolean secureBefore = false;
    private int previousVisibility = View.VISIBLE;

    public static AppLock install(Activity activity) {
        if (!(activity instanceof FragmentActivity)) {
            throw new IllegalStateException("Biometric host is not a FragmentActivity");
        }
        return new AppLock((FragmentActivity) activity);
    }

    private AppLock(FragmentActivity activity) {
        this.activity = activity;
        this.content = activity.findViewById(android.R.id.content);
        if (content == null) throw new IllegalStateException("Missing content view");
        authenticators = (Build.VERSION.SDK_INT >= 30
            ? BiometricManager.Authenticators.BIOMETRIC_STRONG
            : BiometricManager.Authenticators.BIOMETRIC_WEAK)
            | BiometricManager.Authenticators.DEVICE_CREDENTIAL;

        cover = new FrameLayout(activity);
        cover.setBackgroundColor(Color.rgb(250, 249, 244));
        cover.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        cover.setClickable(true);
        cover.setFocusable(true);
        LinearLayout panel = new LinearLayout(activity);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        int pad = Math.round(24 * activity.getResources().getDisplayMetrics().density);
        panel.setPadding(pad, pad, pad, pad);
        TextView title = new TextView(activity);
        title.setText("منصة الدواء الوطنية\nالتطبيق مقفل");
        title.setTextColor(Color.rgb(69, 92, 37));
        title.setTextSize(24);
        title.setGravity(Gravity.CENTER);
        panel.addView(title);
        message = new TextView(activity);
        message.setTextSize(16);
        message.setTextColor(Color.DKGRAY);
        message.setGravity(Gravity.CENTER);
        message.setPadding(0, pad, 0, pad);
        panel.addView(message);
        unlock = new Button(activity);
        unlock.setText("فتح بالبصمة أو قفل الهاتف");
        unlock.setOnClickListener(v -> authenticate());
        panel.addView(unlock);
        settings = new Button(activity);
        settings.setText("إعداد قفل الهاتف");
        settings.setOnClickListener(v -> {
            try { activity.startActivity(new Intent(Settings.ACTION_SECURITY_SETTINGS)); }
            catch (Exception e) { message.setText("افتح إعدادات الأمان من الهاتف لتفعيل القفل."); }
        });
        panel.addView(settings);
        Button exit = new Button(activity);
        exit.setText("إغلاق التطبيق");
        exit.setOnClickListener(v -> activity.finishAndRemoveTask());
        panel.addView(exit);
        FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER);
        cover.addView(panel, params);
        prompt = new BiometricPrompt(activity, ContextCompat.getMainExecutor(activity),
            new BiometricPrompt.AuthenticationCallback() {
                @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                    pending = false;
                    if (!destroyed && resumed && locked) reveal();
                    else if (!destroyed) refresh("أعد التحقق لفتح التطبيق.");
                }
                @Override public void onAuthenticationError(int code, CharSequence error) {
                    pending = false;
                    if (!destroyed && locked) refresh("لم يكتمل التحقق. يمكنك المحاولة مجددًا.");
                }
                @Override public void onAuthenticationFailed() {
                    if (!destroyed && locked) message.setText("لم تُطابق البصمة. حاول مجددًا.");
                }
            });
        activity.getApplication().registerActivityLifecycleCallbacks(this);
        conceal();
        cover.post(() -> { if (resumed && locked && !destroyed) authenticate(); });
    }

    private boolean deviceSecure() {
        KeyguardManager manager = (KeyguardManager) activity.getSystemService(Context.KEYGUARD_SERVICE);
        return manager != null && manager.isDeviceSecure();
    }

    private void refresh(String detail) {
        boolean ready = deviceSecure();
        unlock.setEnabled(ready && !pending);
        settings.setVisibility(ready ? View.GONE : View.VISIBLE);
        message.setText(ready ? detail : "فعّل بصمة أو رمز قفل الهاتف أولًا لحماية بيانات التطبيق.");
    }

    private void conceal() {
        if (locked || destroyed) return;
        locked = true;
        secureBefore = (activity.getWindow().getAttributes().flags
            & WindowManager.LayoutParams.FLAG_SECURE) != 0;
        activity.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        previousVisibility = content.getVisibility();
        content.setVisibility(View.INVISIBLE);
        ViewGroup decor = (ViewGroup) activity.getWindow().getDecorView();
        decor.addView(cover, new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        cover.bringToFront();
        cover.requestFocus();
        refresh("تحقق من هويتك لفتح التطبيق.");
    }

    private void reveal() {
        if (!locked) return;
        if (cover.getParent() instanceof ViewGroup) {
            ((ViewGroup) cover.getParent()).removeView(cover);
        }
        content.setVisibility(previousVisibility);
        if (!secureBefore) activity.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
        locked = false;
    }

    private void authenticate() {
        if (!locked || pending || destroyed || !resumed) return;
        if (!deviceSecure()) {
            refresh("");
            return;
        }
        pending = true;
        unlock.setEnabled(false);
        try {
            BiometricPrompt.PromptInfo info = new BiometricPrompt.PromptInfo.Builder()
                .setTitle("فتح منصة الدواء الوطنية")
                .setSubtitle("استخدم بصمة الهاتف أو رمز قفل الشاشة")
                .setAllowedAuthenticators(authenticators)
                .build();
            prompt.authenticate(info);
        } catch (Exception e) {
            pending = false;
            refresh("تعذر بدء التحقق. راجع إعدادات قفل الهاتف ثم حاول مجددًا.");
        }
    }

    /** Must be called on the UI thread. */
    public void lockNow() {
        if (destroyed) return;
        conceal();
        refresh("تحقق من هويتك لفتح التطبيق.");
    }

    @Override public void onActivityResumed(Activity a) {
        if (a != activity || destroyed) return;
        resumed = true;
        if (locked && !pending) {
            refresh("تحقق من هويتك لفتح التطبيق.");
            cover.post(() -> authenticate());
        }
    }
    @Override public void onActivityPaused(Activity a) {
        if (a != activity || destroyed) return;
        resumed = false;
        conceal();
    }
    @Override public void onActivityStopped(Activity a) {
        if (a == activity && !destroyed) conceal();
    }
    @Override public void onActivityDestroyed(Activity a) {
        if (a != activity) return;
        destroyed = true;
        if (pending) prompt.cancelAuthentication();
        activity.getApplication().unregisterActivityLifecycleCallbacks(this);
    }
    @Override public void onActivityCreated(Activity a, Bundle b) {}
    @Override public void onActivityStarted(Activity a) {}
    @Override public void onActivitySaveInstanceState(Activity a, Bundle b) {}
}
