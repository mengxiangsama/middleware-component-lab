<xsl:stylesheet version="1.0"
  xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
  xmlns:c="urn:lab:carrier-manifest" exclude-result-prefixes="c">
  <xsl:output method="xml" encoding="UTF-8"/>
  <xsl:param name="warehouse"/>
  <xsl:key name="mapping" match="mappings/state"
    use="concat(string-length(@carrier), ':', @carrier, @event)"/>

  <xsl:template match="/batch">
    <warehouse-import warehouse="{$warehouse}">
      <xsl:for-each select="c:manifest/c:shipment[@warehouse=$warehouse]">
        <xsl:variable name="state"
          select="key('mapping', concat(string-length(@carrier), ':', @carrier, @event))"/>
        <xsl:choose>
          <xsl:when test="count($state)=1">
            <accepted tracking="{@tracking}" carrier="{@carrier}" status="{$state/@status}"/>
          </xsl:when>
          <xsl:when test="not($state)">
            <unmapped tracking="{@tracking}" carrier="{@carrier}" source-code="{@event}"/>
          </xsl:when>
          <xsl:otherwise>
            <xsl:message terminate="yes">duplicate carrier mapping</xsl:message>
          </xsl:otherwise>
        </xsl:choose>
      </xsl:for-each>
    </warehouse-import>
  </xsl:template>
</xsl:stylesheet>
