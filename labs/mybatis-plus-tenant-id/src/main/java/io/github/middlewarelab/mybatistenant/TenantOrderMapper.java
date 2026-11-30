package io.github.middlewarelab.mybatistenant;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import org.apache.ibatis.annotations.Mapper;

@Mapper
interface TenantOrderMapper extends BaseMapper<TenantOrder> {
}
