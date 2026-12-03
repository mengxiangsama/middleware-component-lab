package io.github.middlewarelab.dubbo;

import org.apache.dubbo.common.URL;
import org.apache.dubbo.config.ApplicationConfig;
import org.apache.dubbo.config.ProtocolConfig;
import org.apache.dubbo.config.RegistryConfig;
import org.apache.dubbo.config.ServiceConfig;
import org.apache.dubbo.config.bootstrap.DubboBootstrap;
import org.apache.dubbo.rpc.RpcContext;
import org.apache.dubbo.rpc.model.FrameworkModel;

import java.net.InetSocketAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Set;

public final class LocalQuoteProvider {
    static final String LOOPBACK = "::1";
    private static final Set<String> LOOPBACK_NAMES = Set.of("::1", "0:0:0:0:0:0:0:1",
            "[::1]", "[0:0:0:0:0:0:0:1]");

    private LocalQuoteProvider() {
    }

    public static void main(String[] arguments) throws Exception {
        FrameworkModel framework = new FrameworkModel();
        try {
            DubboBootstrap provider = DubboBootstrap.newInstance(framework);
            ShipmentQuoteService pricing = new WarehouseShipmentQuote();

            ProtocolConfig triple = new ProtocolConfig("tri", -1);
            triple.setHost(LOOPBACK);
            ServiceConfig<ShipmentQuoteService> service =
                    new ServiceConfig<>(provider.getApplicationModel().getDefaultModule());
            service.setInterface(ShipmentQuoteService.class);
            service.setRef((warehouse, cartons) -> {
                InetSocketAddress peer = RpcContext.getServiceContext().getRemoteAddress();
                if (peer == null || peer.getPort() <= 0 || !LOOPBACK_NAMES.contains(peer.getHostString())) {
                    throw new IllegalStateException("Expected a connected loopback peer: " + peer);
                }
                System.out.println("LOOPBACK_RPC " + warehouse);
                return pricing.quote(warehouse, cartons);
            });

            provider.application(application("shipment-quote-provider"))
                    .registry(new RegistryConfig(RegistryConfig.NO_AVAILABLE))
                    .protocol(triple)
                    .service(service)
                    .start();

            URL endpoint = service.getExportedUrls().stream()
                    .filter(url -> "tri".equals(url.getProtocol()))
                    .findFirst().orElseThrow();
            if (!LOOPBACK.equals(endpoint.getParameter("bind.ip")) || endpoint.getParameter("anyhost", true)) {
                throw new IllegalStateException("The test provider must bind to loopback");
            }
            Path ready = Path.of(arguments[0]);
            Path pending = ready.resolveSibling("provider-port-pending");
            Files.writeString(pending, Integer.toString(endpoint.getPort()));
            Files.move(pending, ready, StandardCopyOption.ATOMIC_MOVE);

            // The test signals shutdown by closing this child process's stdin.
            System.in.read();
        } finally {
            framework.destroy();
        }
        System.exit(0);
    }

    static ApplicationConfig application(String name) {
        ApplicationConfig config = new ApplicationConfig(name);
        config.setQosEnable(false);
        config.setEnableFileCache(false);
        return config;
    }
}
