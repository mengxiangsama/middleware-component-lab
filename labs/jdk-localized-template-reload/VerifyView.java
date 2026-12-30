import java.awt.GraphicsEnvironment;
import java.math.BigDecimal;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.FutureTask;
import javax.swing.JLabel;
import javax.swing.SwingUtilities;

public final class VerifyView {
    // One instance per page. The event thread owns the token and both labels.
    static final class View {
        final JLabel banner = new JLabel();
        final JLabel detail = new JLabel();
        private Object pending;

        View() {
            banner.putClientProperty("html.disable", Boolean.TRUE);
            detail.putClientProperty("html.disable", Boolean.TRUE);
            reset();
        }

        void reset() {
            require(SwingUtilities.isEventDispatchThread());
            pending = null;
            showPair("", "");
        }

        Object begin() {
            reset();
            pending = new Object();
            return pending;
        }

        // Supply immutable template output. Empty also represents cancellation or failure.
        void complete(Object token, Map<String, String> result) {
            SwingUtilities.invokeLater(() -> {
                if (token == null || token != pending) return;
                pending = null;
                String top = result.get("banner");
                String body = result.get("detail");
                if (top == null || body == null || top.isBlank() || body.isBlank()) {
                    showPair("", "");
                } else {
                    showPair(top, body);
                }
            });
        }

        private void showPair(String top, String body) {
            banner.setText(top);
            detail.setText(body);
            banner.setVisible(!top.isEmpty());
            detail.setVisible(!body.isEmpty());
        }
    }

    private static void require(boolean ok) {
        if (!ok) throw new AssertionError("unexpected view state");
    }

    private static <T> T edt(Callable<T> action) throws Exception {
        var task = new FutureTask<>(action);
        SwingUtilities.invokeAndWait(task);
        return task.get();
    }

    private static void expect(View view, Map<String, String> expected) throws Exception {
        edt(() -> {
            require(view.banner.getText().equals(expected.getOrDefault("banner", "")));
            require(view.detail.getText().equals(expected.getOrDefault("detail", "")));
            require(view.banner.isVisible() == !expected.isEmpty());
            require(view.detail.isVisible() == !expected.isEmpty());
            return true;
        });
    }

    private static Verify.Notice notice(String remaining) {
        return new Verify.Notice("09:00", "18:00", new BigDecimal("100"), new BigDecimal(remaining));
    }

    public static void main(String[] args) throws Exception {
        require(GraphicsEnvironment.isHeadless());
        var templates = Verify.sampleTemplates();
        var old = templates.render(notice("12.34"));
        var hidden = templates.render(notice("0.004"));
        var zero = templates.render(notice("0"));
        require(old.size() == 2 && hidden.isEmpty() && zero.get("detail").startsWith("Sisa 0,00"));
        var view = edt(View::new);
        view.complete(edt(view::begin), old);
        expect(view, old);

        Object slow = edt(view::begin);
        expect(view, hidden);
        Object latest = edt(view::begin);
        view.complete(latest, hidden);
        view.complete(slow, old);
        view.complete(latest, old);
        expect(view, hidden);
        System.out.println("0.004 then late and duplicate callbacks: both empty and hidden");

        Object staleError = edt(view::begin);
        view.complete(edt(view::begin), zero);
        view.complete(staleError, hidden);
        expect(view, zero);
        System.out.println("zero then stale error: both visible, remaining=0,00");

        view.complete(edt(view::begin), Map.of("banner", "partial"));
        expect(view, hidden);
        Object detached = edt(view::begin);
        edt(() -> { view.reset(); return true; });
        view.complete(detached, old);
        expect(view, hidden);
        System.out.println("partial pair and detached page: both empty and hidden");
    }
}
