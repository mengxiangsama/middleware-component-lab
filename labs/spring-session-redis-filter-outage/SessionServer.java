import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import io.lettuce.core.RedisCommandTimeoutException;
import jakarta.servlet.Filter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletResponse;
import jakarta.servlet.http.HttpServlet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.apache.catalina.Context;
import org.apache.catalina.startup.Tomcat;
import org.apache.tomcat.util.descriptor.web.FilterDef;
import org.apache.tomcat.util.descriptor.web.FilterMap;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.connection.RedisPassword;
import org.springframework.data.redis.connection.RedisStandaloneConfiguration;
import org.springframework.data.redis.connection.lettuce.LettuceClientConfiguration;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.serializer.StringRedisSerializer;
import org.springframework.session.data.redis.RedisSessionRepository;
import org.springframework.session.web.http.SessionRepositoryFilter;

class SessionServer {
    private static void register(Context context, String name, Filter filter) {
        var definition = new FilterDef();
        definition.setFilterName(name);
        definition.setFilterClass(filter.getClass().getName());
        definition.setFilter(filter);
        context.addFilterDef(definition);
        var mapping = new FilterMap();
        mapping.setFilterName(name);
        mapping.addURLPattern("/*");
        mapping.setDispatcher("REQUEST");
        context.addFilterMap(mapping);
    }

    // For this fixture only Session uses Redis; a real shared app should tag
    // session storage errors at their source rather than classify other Redis calls.
    private static class StorageBoundary implements Filter {
        @Override
        public void doFilter(ServletRequest request, ServletResponse response, FilterChain chain)
                throws ServletException, IOException {
            var http = (HttpServletResponse) response;
            try {
                chain.doFilter(request, response);
            } catch (RuntimeException | ServletException failure) {
                if (!isStoreUnavailable(failure) || http.isCommitted()) throw failure;
                http.reset();
                http.setStatus(503);
                http.setContentType("application/json");
                http.setCharacterEncoding("UTF-8");
                http.setHeader("Cache-Control", "no-store");
                http.getWriter().write("{\"code\":\"SESSION_STORE_UNAVAILABLE\"}");
            }
        }
        private boolean isStoreUnavailable(Throwable error) {
            for (int i=0; i<12 && error!=null; i++, error=error.getCause()) {
                if (error instanceof RedisConnectionFailureException || error instanceof RedisCommandTimeoutException) return true;
            }
            return false;
        }
    }

    private static class Draft extends HttpServlet {
        private final String fixtureSecret;
        Draft(String fixtureSecret) {
            this.fixtureSecret = fixtureSecret;
        }
        @Override
        protected void service(HttpServletRequest req, HttpServletResponse resp) throws IOException {
            var path = req.getRequestURI();
            if (req.getMethod().equals("GET") && path.equals("/ready")) {
                resp.setStatus(204);
                return;
            }
            if (req.getMethod().equals("POST") && path.equals("/fixture-session")
                    && fixtureSecret.equals(req.getHeader("X-Lab-Seed"))) {
                var session = req.getSession(true);
                session.setAttribute("fixtureOwner","buyer");
                session.setAttribute("draftQuantity",2);
                resp.setStatus(204);
                return;
            }
            var session = req.getSession(false);
            if (session == null || !"buyer".equals(session.getAttribute("fixtureOwner"))) {
                resp.setStatus(401);
                return;
            }
            if (req.getMethod().equals("POST") && path.equals("/logout")) {
                session.invalidate();
                resp.setStatus(204);
            } else if (path.equals("/draft")) {
                if (req.getMethod().equals("POST")) {
                    session.setAttribute("draftQuantity",9);
                } else if (!req.getMethod().equals("GET")) {
                    resp.setStatus(405);
                    return;
                }
                resp.setContentType("text/plain");
                resp.getWriter().write(session.getAttribute("draftQuantity").toString());
            } else {
                resp.setStatus(404);
            }
        }
    }

    public static void main(String[] args) throws Exception {
        var redis = new RedisStandaloneConfiguration("127.0.0.1", Integer.parseInt(args[0]));
        redis.setPassword(RedisPassword.of(System.getenv("LAB_REDIS_PASSWORD")));
        var client = LettuceClientConfiguration.builder().commandTimeout(Duration.ofMillis(850))
                .shutdownTimeout(Duration.ofMillis(100)).build();
        var connections = new LettuceConnectionFactory(redis, client);
        connections.afterPropertiesSet();
        var template = new RedisTemplate<String,Object>();
        template.setConnectionFactory(connections);
        template.setKeySerializer(new StringRedisSerializer());
        template.setHashKeySerializer(new StringRedisSerializer());
        template.afterPropertiesSet();
        var sessions = new RedisSessionRepository(template);
        sessions.setRedisKeyNamespace("lab:orders");
        sessions.setDefaultMaxInactiveInterval(Duration.ofMinutes(5));
        var tomcat = new Tomcat();
        var errors = new org.apache.catalina.valves.ErrorReportValve();
        errors.setShowReport(false);
        errors.setShowServerInfo(false);
        tomcat.getHost().getPipeline().addValve(errors);
        var work = Path.of(args[1]);
        tomcat.setBaseDir(work.resolve("tomcat").toString());
        tomcat.setPort(0);
        var connector = tomcat.getConnector();
        connector.setProperty("address","127.0.0.1");
        var ctx = tomcat.addContext("", Files.createDirectories(work.resolve("webroot")).toString());
        if ("guarded".equals(args[2])) register(ctx, "boundary", new StorageBoundary());
        register(ctx, "springSessionRepositoryFilter", new SessionRepositoryFilter<>(sessions));
        Tomcat.addServlet(ctx, "draft", new Draft(System.getenv("LAB_FIXTURE_SEED")));
        ctx.addServletMappingDecoded("/*", "draft");
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            try { tomcat.stop(); tomcat.destroy(); } catch (Exception ignored) {}
            connections.destroy();
        }));
        tomcat.start();
        System.out.println("LAB_HTTP_PORT=" + connector.getLocalPort());
        tomcat.getServer().await();
    }
}
