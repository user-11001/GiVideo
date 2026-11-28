package com.givideo.mobile;

import android.app.Activity;
import android.content.ContentValues;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.view.View;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ProgressBar;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileInputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;

/** GiVideo Mobile (beta): скачивание видео движком yt-dlp (Python внутри
 *  приложения через Chaquopy). Бета: одиночные потоки без ffmpeg-склейки,
 *  без расшифровки/перевода. */
public class MainActivity extends Activity {

    private EditText urlEdit;
    private EditText proxyEdit;
    private Spinner qualitySpin;
    private Button downloadBtn;
    private ProgressBar progress;
    private TextView logView;
    private volatile boolean running = false;

    private final List<String> qualityKeys = new ArrayList<>();
    private volatile boolean cancelRequested = false;
    private android.os.Handler uiHandler;
    private Runnable heartbeat;
    private TextView phaseView;
    private String phaseName = "";
    private long phaseStart = 0;

    /** Колбэк из Python (вызывается в рабочем потоке). */
    public static class PyCallback {
        private final MainActivity act;
        PyCallback(MainActivity act) { this.act = act; }

        public void progress(final int pct, final String msg) {
            act.runOnUiThread(() -> act.onProgress(pct, msg));
        }

        public boolean isCancelled() {
            return act.cancelRequested;
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        urlEdit = findViewById(R.id.url);
        qualitySpin = findViewById(R.id.quality);
        downloadBtn = findViewById(R.id.download);
        progress = findViewById(R.id.progress);
        logView = findViewById(R.id.log);
        phaseView = findViewById(R.id.phase);
        uiHandler = new android.os.Handler(getMainLooper());

        Button pasteBtn = findViewById(R.id.paste);
        Button clearBtn = findViewById(R.id.clear);
        proxyEdit = findViewById(R.id.proxy);
        pasteBtn.setOnClickListener(v -> {
            android.content.ClipboardManager cm = getSystemService(
                    android.content.ClipboardManager.class);
            if (cm != null && cm.getPrimaryClip() != null
                    && cm.getPrimaryClip().getItemCount() > 0) {
                CharSequence t = cm.getPrimaryClip().getItemAt(0).getText();
                if (t != null) urlEdit.setText(t.toString().trim());
            } else {
                Toast.makeText(this, "Буфер обмена пуст", Toast.LENGTH_SHORT).show();
            }
        });
        clearBtn.setOnClickListener(v -> {
            urlEdit.setText("");
            progress.setIndeterminate(false);
            progress.setProgress(0);
            phaseView.setText("");
            logView.setText("Вставьте ссылку и нажмите «Скачать».\n"
                            + "Ролик сохраняется в «Загрузки».");
        });

        List<String> labels = new ArrayList<>();
        qualityKeys.clear();
        labels.add("Лучшее в одном файле");
        qualityKeys.add("best");
        labels.add("до 720p (одним потоком)");
        qualityKeys.add("720");
        labels.add("до 480p (одним потоком)");
        qualityKeys.add("480");
        labels.add("до 360p (одним потоком)");
        qualityKeys.add("360");
        qualitySpin.setAdapter(new ArrayAdapter<>(
                this, android.R.layout.simple_spinner_dropdown_item, labels));
        qualitySpin.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(AdapterView<?> p, View v, int pos, long id) {}
            @Override public void onNothingSelected(AdapterView<?> p) {}
        });

        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(getApplicationContext()));
        }

        downloadBtn.setOnClickListener(v -> {
            if (running) {
                // кнопка работает как «Отмена» во время загрузки
                cancelRequested = true;
                log("Отмена — останавливаю…");
                return;
            }
            final String url = urlEdit.getText().toString().trim();
            if (url.isEmpty()) {
                log("Введите ссылку.");
                return;
            }
            final String quality = qualityKeys.get(qualitySpin.getSelectedItemPosition());
            running = true;
            cancelRequested = false;
            downloadBtn.setText("Отмена");
            progress.setProgress(0);
            log("Запускаю движок yt-dlp…");

            new Thread(() -> {
                String resultPath = null;
                String err = null;
                try {
                    PyObject mod = Python.getInstance().getModule("mobile_dl");
                    File priv = new File(getExternalFilesDir(null), "downloads");
                    priv.mkdirs();
                    final String proxy = proxyEdit.getText().toString().trim();
                    PyObject res = mod.callAttr("download", url, quality,
                                               priv.getAbsolutePath(),
                                               new PyCallback(this), proxy);
                    resultPath = res.toString();
                } catch (Exception e) {
                    err = e.getMessage() == null ? e.toString() : e.getMessage();
                }
                final String path = resultPath;
                final String failure = err;
                runOnUiThread(() -> {
                    running = false;
                    stopHeartbeat();
                    downloadBtn.setText("Скачать");
                    progress.setIndeterminate(false);
                    progress.setProgress(0);
                    if (failure != null) {
                        if (cancelRequested) {
                            log("Отменено. Частичный файл удалён не будет — "
                                + "он во внутренней папке приложения.");
                        } else {
                            log("Ошибка: " + failure);
                            Toast.makeText(this, "Ошибка загрузки",
                                           Toast.LENGTH_SHORT).show();
                        }
                        return;
                    }
                    // копия в «Загрузки» (MediaStore, без разрешений на 10+)
                    String saved;
                    try {
                        saved = saveToDownloads(new File(path));
                        log("Готово! Сохранено в «Загрузки»:\n" + saved);
                    } catch (Exception e) {
                        log("Готово! Файл:\n" + path
                            + "\n(в «Загрузки» перенести не удалось: " + e.getMessage() + ")");
                    }
                    Toast.makeText(this, "Готово!", Toast.LENGTH_SHORT).show();
                });
            }).start();
            startHeartbeat();
        });
    }

    /** Пульс: текущая фаза + прошедшие секунды — окно не выглядит
     *  зависшим на медленной сети (видно «Определяю ролик… 45 с»). */
    private void startHeartbeat() {
        phaseStart = System.currentTimeMillis();
        if (heartbeat != null) uiHandler.removeCallbacks(heartbeat);
        heartbeat = new Runnable() {
            @Override public void run() {
                if (!running) return;
                long sec = (System.currentTimeMillis() - phaseStart) / 1000;
                String extra = cancelRequested ? " · отменяю…" : "";
                phaseView.setText(phaseName + " · " + sec + " с" + extra);
                uiHandler.postDelayed(this, 1000);
            }
        };
        uiHandler.post(heartbeat);
    }

    private void stopHeartbeat() {
        if (heartbeat != null) uiHandler.removeCallbacks(heartbeat);
        phaseView.setText("");
    }

    void setPhase(String name) {
        phaseName = name;
        phaseStart = System.currentTimeMillis();
    }

    void onProgress(int pct, String msg) {
        if (pct >= 0) {
            progress.setIndeterminate(false);
            progress.setProgress(Math.min(pct, 100));
        } else {
            // сообщения-фазы («Определяю ролик…», «Скачиваю…») — с пульсом
            setPhase(msg);
            progress.setIndeterminate(true);
        }
        log(msg);
    }

    /** Копирует файл в публичную папку «Загрузки» (MediaStore). */
    private String saveToDownloads(File src) throws Exception {
        ContentValues cv = new ContentValues();
        cv.put(MediaStore.Downloads.DISPLAY_NAME, src.getName());
        cv.put(MediaStore.Downloads.MIME_TYPE, "video/mp4");
        Uri uri = getContentResolver().insert(
                MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
        if (uri == null) throw new Exception("MediaStore вернул пустую ссылку");
        try (OutputStream os = getContentResolver().openOutputStream(uri);
             FileInputStream is = new FileInputStream(src)) {
            byte[] buf = new byte[1 << 16];
            int n;
            while ((n = is.read(buf)) > 0) os.write(buf, 0, n);
        }
        return Environment.DIRECTORY_DOWNLOADS + "/" + src.getName();
    }

    private void log(final String msg) {
        runOnUiThread(() -> {
            logView.append("\n" + msg);
            final int max = 4000;
            if (logView.length() > max) logView.setText(logView.getText().subSequence(
                    logView.length() - max, logView.length()));
        });
    }
}
