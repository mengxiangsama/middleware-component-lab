package io.github.middlewarelab.mybatistenant;

import com.baomidou.mybatisplus.extension.plugins.MybatisPlusInterceptor;
import com.baomidou.mybatisplus.extension.plugins.handler.TenantLineHandler;
import com.baomidou.mybatisplus.extension.plugins.inner.TenantLineInnerInterceptor;
import net.sf.jsqlparser.expression.Expression;
import net.sf.jsqlparser.expression.LongValue;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;

@SpringBootApplication
class TenantOrderApplication {
    @Bean
    MybatisPlusInterceptor mybatisPlusInterceptor() {
        TenantLineHandler handler = new TenantLineHandler() {
            @Override
            public Expression getTenantId() {
                return new LongValue(TenantContext.requireTenantId());
            }
        };

        var interceptor = new MybatisPlusInterceptor();
        interceptor.addInnerInterceptor(new TenantLineInnerInterceptor(handler));
        return interceptor;
    }
}
