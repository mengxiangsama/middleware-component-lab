package io.github.middlewarelab.redisson;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.io.TempDir;
import org.redisson.Redisson;
import org.redisson.api.RedissonClient;
import org.redisson.config.Config;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.file.Files;
import java.nio.file.Path;

import static java.nio.charset.StandardCharsets.US_ASCII;
import static java.util.concurrent.TimeUnit.SECONDS;

abstract class ValkeyFixture {
    private static final String HOST = "127.0.0.1";

    @TempDir
    Path workspace;
    private Process server;
    String address;

    @BeforeEach
    void startValkey() throws Exception {
        int port;
        try (var listener = new ServerSocket()) {
            listener.bind(new InetSocketAddress(HOST, 0));
            port = listener.getLocalPort();
        }

        var binary = System.getenv().getOrDefault("VALKEY_SERVER", "valkey-server");
        var serverLog = workspace.resolve("valkey.log");
        server = new ProcessBuilder(
                binary, "--bind", HOST, "--port", Integer.toString(port),
                "--save", "", "--appendonly", "no", "--dir", workspace.toString())
                .redirectErrorStream(true)
                .redirectOutput(serverLog.toFile())
                .start();
        waitForValkey(server, port, serverLog);
        address = "redis://" + HOST + ":" + port;
    }

    @AfterEach
    void stopValkey() throws InterruptedException {
        if (server != null) {
            stop(server);
        }
    }

    static RedissonClient connect(String address) {
        var config = new Config();
        config.setThreads(2).setNettyThreads(2);
        config.useSingleServer()
                .setAddress(address)
                .setConnectTimeout(2000)
                .setTimeout(2000)
                .setRetryAttempts(0)
                .setConnectionMinimumIdleSize(1)
                .setConnectionPoolSize(2)
                .setSubscriptionConnectionMinimumIdleSize(1)
                .setSubscriptionConnectionPoolSize(2);
        return Redisson.create(config);
    }

    private void waitForValkey(Process server, int port, Path log) throws IOException, InterruptedException {
        var deadline = System.nanoTime() + SECONDS.toNanos(12);
        while (server.isAlive() && System.nanoTime() < deadline) {
            try (var socket = new Socket()) {
                socket.connect(new InetSocketAddress(HOST, port), 400);
                socket.setSoTimeout(400);
                // The port was released before spawn. Check ownership before writing any test policy.
                socket.getOutputStream().write("INFO server\r\n".getBytes(US_ASCII));
                var reply = new BufferedReader(new InputStreamReader(socket.getInputStream(), US_ASCII));
                var header = reply.readLine();
                if (header != null && header.startsWith("$")) {
                    for (String line; (line = reply.readLine()) != null && !line.isEmpty();) {
                        if (line.startsWith("process_id:")) {
                            if (server.isAlive() && line.equals("process_id:" + server.pid())) return;
                            throw new IllegalStateException("Unexpected process on the test port");
                        }
                    }
                }
                throw new IllegalStateException("Cannot verify Valkey process on the test port");
            } catch (IOException notReady) {
                Thread.sleep(100);
            }
        }
        throw new IllegalStateException("Valkey did not become ready\n" + Files.readString(log));
    }

    static void stop(Process process) throws InterruptedException {
        if (process.isAlive()) {
            process.destroy();
            if (!process.waitFor(3, SECONDS)) {
                process.destroyForcibly().waitFor(3, SECONDS);
            }
        }
    }
}
